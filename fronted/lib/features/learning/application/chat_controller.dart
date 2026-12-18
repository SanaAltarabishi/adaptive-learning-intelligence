import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/errors/api_exception.dart';
import '../../../core/providers.dart';
import '../../auth/application/session_controller.dart';
import '../domain/models.dart';

@immutable
class ChatState {
  const ChatState({this.messages = const [], this.sending = false});

  final List<ChatMessage> messages;

  /// A request is in flight (waiting for the first token OR receiving tokens).
  final bool sending;

  /// True while the last message is an assistant message that is still being written.
  bool get streaming => messages.isNotEmpty && messages.last.isStreaming;
}

final chatControllerProvider = NotifierProvider.autoDispose
    .family<ChatController, ChatState, String>(ChatController.new);

class _Request {
  const _Request(this.text, this.activeQuestionId, this.lastQuestionId, this.lastSelectedIndex);

  final String text;
  final String? activeQuestionId;
  final String? lastQuestionId;
  final int? lastSelectedIndex;
}

/// Tutor chat. Tokens are streamed (UI updates are throttled), the final server event replaces
/// the streamed text, and if streaming is unavailable the blocking endpoint is used instead.
class ChatController extends AutoDisposeFamilyNotifier<ChatState, String> {
  static const _uiInterval = Duration(milliseconds: 60);

  StreamSubscription<ChatStreamEvent>? _sub;
  Completer<void>? _running;
  _Request? _last;
  var _alive = true;

  @override
  ChatState build(String arg) {
    ref.watch(sessionControllerProvider.select((s) => s.valueOrNull?.id));
    _alive = true;
    ref.onDispose(() {
      _alive = false;
      _sub?.cancel(); // closes the HTTP stream, so the server stops generating
      _finish();
    });
    return const ChatState();
  }

  void _finish() {
    final running = _running;
    _running = null;
    if (running != null && !running.isCompleted) running.complete();
  }

  Future<void> send(
    String text, {
    String? activeQuestionId,
    String? lastQuestionId,
    int? lastSelectedIndex,
  }) async {
    final message = text.trim();
    if (message.isEmpty || state.sending) return;
    await _run(_Request(message, activeQuestionId, lastQuestionId, lastSelectedIndex),
        history: state.messages);
  }

  /// Re-sends the last question after an error (the failed attempt is dropped).
  Future<void> retry() async {
    final last = _last;
    if (last == null || state.sending) return;
    final messages = [...state.messages];
    while (messages.isNotEmpty && !messages.last.isUser) {
      messages.removeLast(); // error bubble / partial answer
    }
    if (messages.isNotEmpty) messages.removeLast(); // the user message; _run re-adds it
    await _run(last, history: messages);
  }

  /// Stops generation and keeps whatever has been written so far.
  void stop() {
    if (!state.sending) return;
    _sub?.cancel();
    _sub = null;
    final messages = [...state.messages];
    if (state.streaming) {
      final partial = messages.removeLast();
      messages.add(ChatMessage(role: 'assistant', content: partial.content));
    }
    state = ChatState(messages: messages);
    _finish();
  }

  Future<void> _run(_Request request, {required List<ChatMessage> history}) async {
    _last = request;
    state = ChatState(
      messages: [...history, ChatMessage.user(request.text)],
      sending: true,
    );
    final repo = ref.read(learningRepositoryProvider);
    final buffer = StringBuffer();
    var lastPaint = DateTime.fromMillisecondsSinceEpoch(0);
    ChatMessage? result;
    Object? failure;

    void paint({bool force = false}) {
      final now = DateTime.now();
      if (!_alive || (!force && now.difference(lastPaint) < _uiInterval)) return;
      lastPaint = now;
      state = ChatState(
        messages: [
          ...history,
          ChatMessage.user(request.text),
          ChatMessage(role: 'assistant', content: buffer.toString(), isStreaming: true),
        ],
        sending: true,
      );
    }

    final done = _running = Completer<void>();
    _sub = repo
        .chatStream(
          arg,
          request.text,
          history,
          activeQuestionId: request.activeQuestionId,
          lastQuestionId: request.lastQuestionId,
          lastSelectedIndex: request.lastSelectedIndex,
        )
        .listen(
      (event) {
        switch (event) {
          case ChatDelta():
            buffer.write(event.text);
            paint();
          case ChatDone():
            result = event.message;
          case ChatStreamError():
            failure = ApiException(event.message.isEmpty ? 'Tutor error' : event.message);
        }
      },
      onError: (Object error) {
        failure = error;
        if (!done.isCompleted) done.complete();
      },
      onDone: () {
        if (!done.isCompleted) done.complete();
      },
      cancelOnError: true,
    );
    await done.future;
    _sub = null;
    if (!_alive || _running != done) return; // disposed or stopped by the user

    _running = null;
    final shown = [...history, ChatMessage.user(request.text)];
    if (result != null) {
      state = ChatState(messages: [...shown, result!]);
      return;
    }
    if (buffer.isEmpty && _canFallBack(failure)) {
      await _blockingFallback(request, history, shown);
      return;
    }
    final partial = buffer.toString().trim();
    state = ChatState(messages: [
      ...shown,
      if (partial.isNotEmpty) ChatMessage(role: 'assistant', content: partial),
      ChatMessage.error(errorMessage(failure ?? const ApiException('Tutor error'))),
    ]);
  }

  /// Streaming failed before any token: retry once through the blocking endpoint, unless the
  /// error would be identical there (auth, permissions, validation).
  static bool _canFallBack(Object? failure) {
    if (failure is! ApiException) return failure != null;
    return switch (failure.kind) {
      ApiErrorKind.unauthorized ||
      ApiErrorKind.forbidden ||
      ApiErrorKind.validation ||
      ApiErrorKind.notFound =>
        false,
      _ => true,
    };
  }

  Future<void> _blockingFallback(
    _Request request,
    List<ChatMessage> history,
    List<ChatMessage> shown,
  ) async {
    try {
      final reply = await ref.read(learningRepositoryProvider).chat(
            arg,
            request.text,
            history,
            activeQuestionId: request.activeQuestionId,
            lastQuestionId: request.lastQuestionId,
            lastSelectedIndex: request.lastSelectedIndex,
          );
      if (_alive) state = ChatState(messages: [...shown, reply]);
    } on ApiException catch (error) {
      if (_alive) state = ChatState(messages: [...shown, ChatMessage.error(error.message)]);
    }
  }
}
