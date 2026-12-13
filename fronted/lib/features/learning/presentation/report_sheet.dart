import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/constants/app_strings.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../application/report_controller.dart';

/// Opens the "report a question" sheet. Returns true when a report was sent.
Future<bool> showReportSheet(BuildContext context, String questionId) async {
  final sent = await showModalBottomSheet<bool>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    backgroundColor: AppColors.surface,
    builder: (_) => _ReportSheet(questionId: questionId),
  );
  return sent ?? false;
}

class _ReportSheet extends ConsumerWidget {
  const _ReportSheet({required this.questionId});

  final String questionId;

  static String _label(ReportReason reason) => switch (reason) {
        ReportReason.wrongAnswer => AppStrings.reportReasonWrongAnswer,
        ReportReason.unclear => AppStrings.reportReasonUnclear,
        ReportReason.offTopic => AppStrings.reportReasonOffTopic,
        ReportReason.other => AppStrings.reportReasonOther,
      };

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(reportControllerProvider);
    final controller = ref.read(reportControllerProvider.notifier);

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
          for (final reason in ReportReason.values)
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(_label(reason)),
              trailing: Icon(
                state.reason == reason
                    ? Icons.radio_button_checked_rounded
                    : Icons.radio_button_off_rounded,
                color: state.reason == reason
                    ? AppColors.primary
                    : AppColors.inkFaint,
              ),
              onTap: () => controller.setReason(reason),
            ),
          TextField(
            onChanged: controller.setNote,
            maxLength: 500,
            maxLines: 2,
            decoration: const InputDecoration(hintText: AppStrings.reportNoteHint),
          ),
          if (state.error != null)
            Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.sm),
              child: Text(state.error!, style: const TextStyle(color: AppColors.danger)),
            ),
          const SizedBox(height: AppSpacing.sm),
          FilledButton(
            onPressed: state.sending
                ? null
                : () async {
                    final sent = await controller.submit(questionId);
                    if (sent && context.mounted) Navigator.of(context).pop(true);
                  },
            child: state.sending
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
