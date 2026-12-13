import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/errors/api_exception.dart';
import '../../../core/providers.dart';

enum ReportReason {
  wrongAnswer('wrong_answer'),
  unclear('unclear'),
  offTopic('off_topic'),
  other('other');

  const ReportReason(this.apiValue);
  final String apiValue;
}

@immutable
class ReportState {
  const ReportState({
    this.reason = ReportReason.wrongAnswer,
    this.note = '',
    this.sending = false,
    this.error,
  });

  final ReportReason reason;
  final String note;
  final bool sending;
  final String? error;

  ReportState copyWith({
    ReportReason? reason,
    String? note,
    bool? sending,
    String? error,
    bool clearError = false,
  }) =>
      ReportState(
        reason: reason ?? this.reason,
        note: note ?? this.note,
        sending: sending ?? this.sending,
        error: clearError ? null : (error ?? this.error),
      );
}

final reportControllerProvider =
    NotifierProvider.autoDispose<ReportController, ReportState>(
  ReportController.new,
);

class ReportController extends AutoDisposeNotifier<ReportState> {
  var _alive = true;

  @override
  ReportState build() {
    _alive = true;
    ref.onDispose(() => _alive = false);
    return const ReportState();
  }

  void setReason(ReportReason reason) =>
      state = state.copyWith(reason: reason, clearError: true);

  void setNote(String note) => state = state.copyWith(note: note);

  /// Returns true when the report was accepted.
  Future<bool> submit(String questionId) async {
    if (state.sending) return false;
    state = state.copyWith(sending: true, clearError: true);
    final note = state.note.trim();
    try {
      await ref.read(learningRepositoryProvider).report(
            questionId,
            state.reason.apiValue,
            note.isEmpty ? null : note,
          );
      return true;
    } on ApiException catch (error) {
      if (_alive) state = state.copyWith(sending: false, error: error.message);
      return false;
    }
  }
}
