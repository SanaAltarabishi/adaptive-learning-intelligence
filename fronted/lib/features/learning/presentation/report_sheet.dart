import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/constants/app_strings.dart';
import '../../../core/errors/api_exception.dart';
import '../../../core/providers.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';

enum ReportOutcome { cancelled, sent, quarantined }

enum _ReportReason {
  wrongAnswer('wrong_answer', AppStrings.reportReasonWrongAnswer),
  unclear('unclear', AppStrings.reportReasonUnclear),
  offTopic('off_topic', AppStrings.reportReasonOffTopic),
  other('other', AppStrings.reportReasonOther);

  const _ReportReason(this.apiValue, this.label);
  final String apiValue;
  final String label;
}

Future<ReportOutcome> showReportSheet(BuildContext context, String questionId) async {
  final outcome = await showModalBottomSheet<ReportOutcome>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    backgroundColor: AppColors.surface,
    builder: (_) => _ReportSheet(questionId: questionId),
  );
  return outcome ?? ReportOutcome.cancelled;
}

class _ReportSheet extends ConsumerStatefulWidget {
  const _ReportSheet({required this.questionId});
  final String questionId;

  @override
  ConsumerState<_ReportSheet> createState() => _ReportSheetState();
}

class _ReportSheetState extends ConsumerState<_ReportSheet> {
  final _note = TextEditingController();
  _ReportReason _reason = _ReportReason.wrongAnswer;
  bool _sending = false;
  String? _error;

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_sending) return;
    setState(() {
      _sending = true;
      _error = null;
    });
    final note = _note.text.trim();
    try {
      final quarantined = await ref.read(learningRepositoryProvider).report(
            widget.questionId,
            _reason.apiValue,
            note.isEmpty ? null : note,
          );
      if (!mounted) return;
      Navigator.of(context)
          .pop(quarantined ? ReportOutcome.quarantined : ReportOutcome.sent);
    } on ApiException catch (error) {
      if (mounted) {
        setState(() {
          _sending = false;
          _error = error.message;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.fromLTRB(
        AppSpacing.xl,
        0,
        AppSpacing.xl,
        MediaQuery.of(context).viewInsets.bottom + AppSpacing.xl,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text(
            AppStrings.reportTitle,
            style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: AppSpacing.md),
          for (final reason in _ReportReason.values)
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(reason.label),
              trailing: Icon(
                _reason == reason
                    ? Icons.radio_button_checked_rounded
                    : Icons.radio_button_off_rounded,
                color: _reason == reason ? AppColors.primary : AppColors.inkFaint,
              ),
              onTap: () => setState(() {
                _reason = reason;
                _error = null;
              }),
            ),
          TextField(
            controller: _note,
            maxLength: 500,
            maxLines: 2,
            decoration: const InputDecoration(hintText: AppStrings.reportNoteHint),
          ),
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.sm),
              child: Text(_error!, style: const TextStyle(color: AppColors.danger)),
            ),
          const SizedBox(height: AppSpacing.sm),
          FilledButton(
            onPressed: _sending ? null : _submit,
            child: _sending
                ? const SizedBox.square(
                    dimension: 22,
                    child: CircularProgressIndicator(strokeWidth: 2.5, color: Colors.white),
                  )
                : const Text(AppStrings.reportSend),
          ),
        ],
      ),
    );
  }
}
