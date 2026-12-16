import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/constants/app_strings.dart';
import '../../../core/errors/api_exception.dart';
import '../../../core/logging/app_logger.dart';
import '../../../core/providers.dart';
import '../domain/models.dart';
import 'courses_provider.dart';
import 'stage_map_controller.dart';

/// waiting: the test is still being prepared on the server. test: all questions are on screen.
enum PlacementUi { loading, waiting, test, done, error }

@immutable
class PlacementViewState {
  const PlacementViewState({
    this.ui = PlacementUi.loading,
    this.questions = const [],
    this.answers = const {},
    this.result,
    this.error,
    this.submitting = false,
  });

  final PlacementUi ui;
  final List<PlacementQuestion> questions;

  /// question id -> chosen option index. Kept only on the device until the single submit.
  final Map<String, int> answers;
  final PlacementResult? result;
  final String? error;
  final bool submitting;

  int get answered => answers.length;
  bool get complete => questions.isNotEmpty && questions.every((q) => answers.containsKey(q.id));

  PlacementViewState copyWith({
    PlacementUi? ui,
    List<PlacementQuestion>? questions,
    Map<String, int>? answers,
    PlacementResult? result,
    String? error,
    bool? submitting,
  }) =>
      PlacementViewState(
        ui: ui ?? this.ui,
        questions: questions ?? this.questions,
        answers: answers ?? this.answers,
        result: result ?? this.result,
        error: error,
        submitting: submitting ?? this.submitting,
      );
}

final placementControllerProvider = NotifierProvider.autoDispose
    .family<PlacementController, PlacementViewState, String>(PlacementController.new);

/// No question is requested one by one and nothing is generated here: the server hands over the
/// whole prepared test, the student answers, and one request submits everything.
class PlacementController extends AutoDisposeFamilyNotifier<PlacementViewState, String> {
  static const _tag = 'Placement';
  static const _waitPoll = Duration(seconds: 4);

  String? _sessionId;
  Timer? _timer;
  var _alive = true;

  @override
  PlacementViewState build(String arg) {
    _alive = true;
    ref.onDispose(() {
      _alive = false;
      _timer?.cancel();
    });
    Future.microtask(_begin);
    return const PlacementViewState();
  }

  Future<void> _begin() async {
    try {
      final repo = ref.read(learningRepositoryProvider);
      final status = await repo.placementStatus(arg);
      if (!_alive) return;
      switch (status.state) {
        case PlacementState.preparing:
        case PlacementState.unavailable:
          state = state.copyWith(ui: PlacementUi.waiting);
          _timer?.cancel();
          _timer = Timer(_waitPoll, _begin);
        case PlacementState.notStarted:
        case PlacementState.active:
          final started =
              status.state == PlacementState.active ? status : await repo.startPlacement(arg);
          _sessionId = started.sessionId;
          await _loadTest();
        case PlacementState.done:
        case PlacementState.skipped:
          _finishedElsewhere();
      }
    } on Object catch (error) {
      _fail(error);
    }
  }

  Future<void> _loadTest() async {
    final id = _sessionId;
    if (id == null) {
      _finishedElsewhere();
      return;
    }
    final test = await ref.read(learningRepositoryProvider).placementTest(id);
    if (!_alive) return;
    if (test.result != null) {
      _complete(test.result);
      return;
    }
    state = state.copyWith(ui: PlacementUi.test, questions: test.questions);
  }

  void select(String questionId, int index) {
    if (state.ui != PlacementUi.test || state.submitting) return;
    state = state.copyWith(answers: {...state.answers, questionId: index});
  }

  Future<void> submit() async {
    final id = _sessionId;
    if (id == null || !state.complete || state.submitting) return; // no double submit
    state = state.copyWith(submitting: true);
    try {
      final result = await ref.read(learningRepositoryProvider).submitPlacement(id, state.answers);
      if (!_alive) return;
      _complete(result);
    } on Object catch (error) {
      if (!_alive) return;
      AppLog.w(_tag, 'submit failed', error: error);
      // The answers stay on screen: the student can simply press submit again.
      state = state.copyWith(
        submitting: false,
        error: error is ApiException ? error.message : AppStrings.errUnknown,
      );
    }
  }

  Future<bool> skip() async {
    if (state.submitting) return false;
    state = state.copyWith(submitting: true);
    try {
      await ref.read(learningRepositoryProvider).skipPlacement(arg);
      if (!_alive) return false;
      _timer?.cancel();
      _refreshOutside();
      state = state.copyWith(ui: PlacementUi.done, submitting: false);
      return true;
    } on Object catch (error) {
      _fail(error);
      return false;
    }
  }

  void _complete(PlacementResult? result) {
    _timer?.cancel();
    _refreshOutside();
    state = state.copyWith(ui: PlacementUi.done, result: result, submitting: false);
  }

  void _finishedElsewhere() {
    _refreshOutside();
    state = state.copyWith(ui: PlacementUi.done);
  }

  void _refreshOutside() {
    ref.invalidate(placementStatusProvider(arg));
    ref.invalidate(stageMapProvider(arg));
  }

  void _fail(Object error) {
    if (!_alive) return;
    AppLog.w(_tag, 'placement failed', error: error);
    state = state.copyWith(
      ui: PlacementUi.error,
      error: error is ApiException ? error.message : AppStrings.errUnknown,
      submitting: false,
    );
  }

  Future<void> retry() async {
    state = state.copyWith(ui: PlacementUi.loading);
    await _begin();
  }
}
