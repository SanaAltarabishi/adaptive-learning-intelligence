import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/errors/api_exception.dart';
import '../../../core/logging/app_logger.dart';
import '../../../core/providers.dart';
import '../domain/learning_repository.dart';
import '../domain/models.dart';

enum QuizPhase { loading, question, submitting, feedback, finished, error }

enum QuizRetry { start, next }

const _unset = Object();

@immutable
class QuizState {
  const QuizState({
    this.phase = QuizPhase.loading,
    this.question,
    this.selectedIndex,
    this.result,
    this.message,
    this.retry = QuizRetry.start,
    this.passed = false,
    this.stars = 0,
    this.answered = 0,
  });

  final QuizPhase phase;
  final QuizQuestion? question;
  final int? selectedIndex;
  final AnswerResult? result;

  /// Error text. Shown full-screen in [QuizPhase.error], inline in [QuizPhase.question].
  final String? message;
  final QuizRetry retry;
  final bool passed;
  final int stars;
  final int answered;

  QuizState copyWith({
    QuizPhase? phase,
    Object? question = _unset,
    Object? selectedIndex = _unset,
    Object? result = _unset,
    Object? message = _unset,
    QuizRetry? retry,
    bool? passed,
    int? stars,
    int? answered,
  }) =>
      QuizState(
        phase: phase ?? this.phase,
        question: identical(question, _unset)
            ? this.question
            : question as QuizQuestion?,
        selectedIndex: identical(selectedIndex, _unset)
            ? this.selectedIndex
            : selectedIndex as int?,
        result:
            identical(result, _unset) ? this.result : result as AnswerResult?,
        message: identical(message, _unset) ? this.message : message as String?,
        retry: retry ?? this.retry,
        passed: passed ?? this.passed,
        stars: stars ?? this.stars,
        answered: answered ?? this.answered,
      );
}

/// One quiz run for one stage (argument = concept id). Auto-disposed when the screen closes.
final quizControllerProvider = NotifierProvider.autoDispose
    .family<QuizController, QuizState, String>(QuizController.new);

class QuizController extends AutoDisposeFamilyNotifier<QuizState, String> {
  static const _tag = 'Quiz';

  String? _sessionId;
  var _alive = true;

  LearningRepository get _repository => ref.read(learningRepositoryProvider);

  @override
  QuizState build(String arg) {
    _alive = true;
    ref.onDispose(() => _alive = false);
    Future<void>.microtask(start);
    return const QuizState();
  }

  Future<void> start() async {
    if (!_alive) return;
    _sessionId = null;
    state = const QuizState();
    try {
      _sessionId = await _repository.startQuiz(arg);
      AppLog.i(_tag, 'session $_sessionId started for stage $arg');
      await _loadNext();
    } on ApiException catch (error) {
      _fail(error, QuizRetry.start);
    }
  }

  void select(int index) {
    if (state.phase != QuizPhase.question) return;
    state = state.copyWith(selectedIndex: index, message: null);
  }

  Future<void> submit() async {
    final question = state.question;
    final selected = state.selectedIndex;
    if (state.phase != QuizPhase.question || question == null || selected == null) {
      return;
    }
    state = state.copyWith(phase: QuizPhase.submitting, message: null);
    try {
      final result = await _repository.answer(_sessionId!, question.id, selected);
      if (!_alive) return;
      AppLog.d(_tag,
          'answered ${question.id}: correct=${result.correct} p=${result.pKnown.toStringAsFixed(2)} outcome=${result.outcome.name}');
      state = state.copyWith(
        phase: QuizPhase.feedback,
        result: result,
        answered: state.answered + 1,
      );
    } on ApiException catch (error) {
      if (!_alive) return;
      state = state.copyWith(phase: QuizPhase.question, message: error.message);
    }
  }

  /// After the feedback card: next question, or the final result.
  Future<void> advance() async {
    final result = state.result;
    if (state.phase != QuizPhase.feedback || result == null) return;
    if (result.outcome == QuizOutcome.keepGoing) {
      await _loadNext();
    } else {
      state = state.copyWith(
        phase: QuizPhase.finished,
        passed: result.outcome == QuizOutcome.passed,
        stars: result.stars,
      );
    }
  }

  Future<void> retry() => state.retry == QuizRetry.start ? start() : _loadNext();

  Future<void> _loadNext() async {
    if (!_alive) return;
    state = state.copyWith(
      phase: QuizPhase.loading,
      question: null,
      selectedIndex: null,
      result: null,
      message: null,
    );
    try {
      final next = await _repository.nextQuestion(_sessionId!);
      if (!_alive) return;
      final question = next.question;
      if (question == null) {
        state = state.copyWith(
          phase: QuizPhase.finished,
          question: null,
          passed: next.outcome == QuizOutcome.passed,
        );
        return;
      }
      state = state.copyWith(phase: QuizPhase.question, question: question);
    } on ApiException catch (error) {
      _fail(error, QuizRetry.next);
    }
  }

  void _fail(ApiException error, QuizRetry retry) {
    if (!_alive) return;
    AppLog.w(_tag, 'failed (${retry.name}): ${error.message}');
    state = state.copyWith(
      phase: QuizPhase.error,
      message: error.message,
      retry: retry,
    );
  }
}
