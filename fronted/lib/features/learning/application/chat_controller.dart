import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/errors/api_exception.dart';
import '../../../core/providers.dart';
import '../domain/models.dart';

@immutable
class ChatState {
  const ChatState({this.messages = const [], this.sending = false});

  final List<ChatMessage> messages;
  final bool sending;
}

/// Tutor conversation for one stage (argument = concept id). Kept alive while the app
/// runs, so leaving the stage and coming back does not lose the conversation.
final chatControllerProvider =
    NotifierProvider.family<ChatController, ChatState, String>(ChatController.new);

class ChatController extends FamilyNotifier<ChatState, String> {
  @override
  ChatState build(String arg) => const ChatState();

  Future<void> send(String text) async {
    final message = text.trim();
    if (message.isEmpty || state.sending) return;

    final history = state.messages;
    state = ChatState(
      messages: [...history, ChatMessage.user(message)],
      sending: true,
    );
    try {
      final reply =
          await ref.read(learningRepositoryProvider).chat(arg, message, history);
      state = ChatState(messages: [...state.messages, reply]);
    } on ApiException catch (error) {
      state = ChatState(
        messages: [...state.messages, ChatMessage.error(error.message)],
      );
    }
  }
}
