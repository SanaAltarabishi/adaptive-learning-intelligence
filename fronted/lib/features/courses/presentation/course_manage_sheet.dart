import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/constants/app_strings.dart';
import '../../../core/constants/pipeline_strings.dart';
import '../../../core/errors/api_exception.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../../../core/widgets/async_value_view.dart';
import '../../../core/widgets/surface_card.dart';
import '../../learning/domain/models.dart';
import '../application/courses_controller.dart';
import '../domain/course_status_info.dart';

class CourseManageSheet extends ConsumerStatefulWidget {
  const CourseManageSheet({super.key, required this.course});

  final Course course;

  @override
  ConsumerState<CourseManageSheet> createState() => _CourseManageSheetState();
}

class _CourseManageSheetState extends ConsumerState<CourseManageSheet> {
  final _scroll = ScrollController();

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final course = widget.course;
    final status = ref.watch(courseStatusProvider(course.id));
    final documents = ref.watch(courseDocumentsProvider(course.id));
    final state = ref.watch(coursesControllerProvider);
    final controller = ref.read(coursesControllerProvider.notifier);
    final height = MediaQuery.of(context).size.height * 0.85;

    return SizedBox(
      height: height,
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.xl),
            child: Row(
              children: [
                Expanded(
                  child: Text(
                    course.title,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                        fontSize: 19, fontWeight: FontWeight.w800),
                  ),
                ),
                IconButton(
                  tooltip: AppStrings.refresh,
                  onPressed: () {
                    ref.invalidate(courseStatusProvider(course.id));
                    ref.invalidate(courseDocumentsProvider(course.id));
                  },
                  icon: const Icon(Icons.refresh_rounded),
                ),
              ],
            ),
          ),
          Expanded(
            child: Scrollbar(
              controller: _scroll,
              thumbVisibility: true,
              child: ListView(
                controller: _scroll,
                padding: const EdgeInsets.fromLTRB(
                    AppSpacing.xl, 0, AppSpacing.xl, AppSpacing.lg),
                children: [
                  _MessageSlot(message: state.message, isError: state.isError),
                  PipelineStepper(info: status.valueOrNull),
                  const SizedBox(height: AppSpacing.md),
                  _Stats(
                    info: status.valueOrNull,
                    loading: status.isLoading && !status.hasValue,
                    errorText: status.hasError && !status.hasValue
                        ? errorMessage(status.error!)
                        : null,
                  ),
                  const SizedBox(height: AppSpacing.lg),
                  const Text(
                    AppStrings.filesTitle,
                    style: TextStyle(fontSize: 15, fontWeight: FontWeight.w800),
                  ),
                  const SizedBox(height: AppSpacing.xs),
                  _FixedBox(
                    child: AsyncValueView<List<CourseDocument>>(
                      value: documents,
                      onRetry: () =>
                          ref.invalidate(courseDocumentsProvider(course.id)),
                      data: (items) => items.isEmpty
                          ? const _EmptyHint(text: AppStrings.noFiles)
                          : ListView(
                              children: [
                                for (final doc in items)
                                  ListTile(
                                    dense: true,
                                    contentPadding: EdgeInsets.zero,
                                    leading: const Icon(
                                        Icons.description_outlined,
                                        size: 20),
                                    title: Text(doc.label,
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis),
                                    trailing: IconButton(
                                      tooltip: AppStrings.deleteFile,
                                      onPressed: (state.busy ||
                                              documents.valueOrNull?.isEmpty ==
                                                  true)
                                          ? null
                                          : () => _confirm(
                                                context,
                                                title:
                                                    AppStrings.deleteFileTitle,
                                                body: AppStrings.deleteFileBody,
                                                onYes: () =>
                                                    controller.deleteDocument(
                                                        course.id, doc.id),
                                              ),
                                      icon: const Icon(
                                          Icons.delete_outline_rounded,
                                          size: 20),
                                    ),
                                  ),
                              ],
                            ),
                    ),
                  ),
                  const SizedBox(height: AppSpacing.md),
                  _UploadList(
                    items: state.uploadsFor(course.id),
                    onRetry: (id) => controller.retryUpload(course.id, id),
                  ),
                  const SizedBox(height: AppSpacing.sm),
                  const Text(
                    PipelineStrings.uploadHint,
                    style: TextStyle(fontSize: 12, color: AppColors.inkSoft),
                  ),
                ],
              ),
            ),
          ),
          // Actions never scroll away and never move.
          Padding(
            padding: const EdgeInsets.fromLTRB(
                AppSpacing.xl, AppSpacing.sm, AppSpacing.xl, AppSpacing.lg),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                FilledButton.icon(
                  onPressed: () => controller
                      .uploadMaterial(course.id), // queues; never blocks
                  icon: const Icon(Icons.upload_file_rounded),
                  label: const Text(AppStrings.uploadMaterial),
                ),
                const SizedBox(height: AppSpacing.sm),
                Row(
                  children: [
                    Expanded(
                      child: OutlinedButton.icon(
                        style: OutlinedButton.styleFrom(
                            minimumSize: const Size.fromHeight(44)),
                        onPressed: state.busy
                            ? null
                            : () => _confirm(
                                  context,
                                  title: AppStrings.reprocessTitle,
                                  body: AppStrings.reprocessBody,
                                  onYes: () => controller.reprocess(course.id),
                                ),
                        icon: const Icon(Icons.autorenew_rounded),
                        label: const Text(AppStrings.reprocess),
                      ),
                    ),
                    const SizedBox(width: AppSpacing.sm),
                    // Always enabled: deleting stops a running upload and hides the course at once.
                    Expanded(
                      child: TextButton.icon(
                        style: TextButton.styleFrom(
                          foregroundColor: AppColors.danger,
                          minimumSize: const Size.fromHeight(44),
                        ),
                        onPressed: () => _confirm(
                          context,
                          title: AppStrings.deleteCourseTitle,
                          body: AppStrings.deleteCourseBody,
                          onYes: () async {
                            if (context.mounted)
                              Navigator.of(context).maybePop();
                            await controller.deleteCourse(course.id);
                          },
                        ),
                        icon: const Icon(Icons.delete_forever_rounded),
                        label: const Text(AppStrings.deleteCourse),
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

Future<void> _confirm(
  BuildContext context, {
  required String title,
  required String body,
  required Future<void> Function() onYes,
}) async {
  final confirmed = await showDialog<bool>(
    context: context,
    builder: (dialogContext) => AlertDialog(
      title: Text(title),
      content: Text(body),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(dialogContext, false),
          child: const Text(AppStrings.cancel),
        ),
        FilledButton(
          style: FilledButton.styleFrom(minimumSize: const Size(110, 44)),
          onPressed: () => Navigator.pop(dialogContext, true),
          child: const Text(AppStrings.confirm),
        ),
      ],
    ),
  );
  if (confirmed == true) await onYes();
}
//_________________________________________________
// Always occupies the same space, with or without a message.
class _MessageSlot extends StatelessWidget {
  const _MessageSlot({required this.message, required this.isError});

  final String? message;
  final bool isError;

  @override
  Widget build(BuildContext context) => SizedBox(
        height: 44,
        child: Align(
          alignment: Alignment.centerLeft,
          child: message == null
              ? null
              : Container(
                  padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.md, vertical: AppSpacing.sm),
                  decoration: BoxDecoration(
                    color: isError
                        ? const Color(0xFFFEF3F2)
                        : const Color(0xFFECFDF3),
                    borderRadius: BorderRadius.circular(AppRadius.sm),
                  ),
                  child: Text(
                    message!,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 12,
                      color: isError ? AppColors.danger : AppColors.success,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
        ),
      );
}
//_________________________________________________
// A box of constant height: long lists scroll inside it instead of growing the sheet.
class _FixedBox extends StatelessWidget {
  const _FixedBox({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) => Container(
        height: _boxHeight,
        decoration: BoxDecoration(
          border: Border.all(color: AppColors.border),
          borderRadius: BorderRadius.circular(AppRadius.md),
        ),
        padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
        child: child,
      );
}

const _boxHeight = 156.0;

class _EmptyHint extends StatelessWidget {
  const _EmptyHint({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) => Center(
        child: Text(text,
            textAlign: TextAlign.center,
            style: const TextStyle(color: AppColors.inkSoft, fontSize: 13)),
      );
}

class _Stats extends StatelessWidget {
  const _Stats({this.info, this.loading = false, this.errorText});

  final CourseStatusInfo? info;
  final bool loading;
  final String? errorText;

  @override
  Widget build(BuildContext context) {
    final job = info?.job;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(
              child: _Stat(
                label: AppStrings.statConcepts,
                value: info?.concepts,
                loading: loading,
              ),
            ),
            const SizedBox(width: AppSpacing.sm),
            Expanded(
              child: _Stat(
                label: AppStrings.statActiveQuestions,
                value: info?.activeQuestions,
                loading: loading,
              ),
            ),
            const SizedBox(width: AppSpacing.sm),
            Expanded(
              child: _Stat(
                label: AppStrings.statRejectedQuestions,
                value: info?.rejectedQuestions,
                loading: loading,
              ),
            ),
          ],
        ),
        const SizedBox(height: AppSpacing.sm),
        if (errorText != null)
          Text(errorText!,
              style: const TextStyle(fontSize: 12, color: AppColors.danger))
        else
          Text(
            '${AppStrings.lastJob}: '
            '${job == null ? AppStrings.noJob : AppStrings.jobSummary(job.status, job.attempts)}',
            style: const TextStyle(fontSize: 13, color: AppColors.inkSoft),
          ),
        if (job?.lastError != null)
          Padding(
            padding: const EdgeInsets.only(top: AppSpacing.xs),
            child: SelectableText(
              job!.lastError!,
              style: const TextStyle(fontSize: 12, color: AppColors.danger),
            ),
          ),
        if (info?.detail != null && info!.detail!.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: AppSpacing.xs),
            child: SelectableText(
              info!.detail!,
              style: const TextStyle(fontSize: 12, color: AppColors.inkSoft),
            ),
          ),
      ],
    );
  }
}
//_________________________________________________
class _Stat extends StatelessWidget {
  const _Stat({required this.label, required this.value, this.loading = false});

  final String label;
  final int? value;
  final bool loading;

  @override
  Widget build(BuildContext context) => SurfaceCard(
        padding: const EdgeInsets.symmetric(
            horizontal: AppSpacing.md, vertical: AppSpacing.sm),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              value != null ? '$value' : (loading ? '…' : '0'),
              style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 2),
            Text(label,
                style: const TextStyle(fontSize: 11, color: AppColors.inkSoft)),
          ],
        ),
      );
}
//_________________________________________________
// Server-driven stepper. Always four rows and one explanation line of fixed height, so the sheet keeps its size from "nothing uploaded" to "ready".
class PipelineStepper extends StatelessWidget {
  const PipelineStepper({super.key, required this.info});

  final CourseStatusInfo? info;

  static const _keys = [
    'analyzing',
    'planning',
    'preparing_level_test',
    'generating_stages',
  ];

  @override
  Widget build(BuildContext context) {
    final i = info;
    final byKey = {
      for (final s in i?.steps ?? const <PipelineStep>[]) s.key: s
    };
    final phase = i?.phase ?? 'unknown';
    return SurfaceCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            phase == 'ready'
                ? PipelineStrings.allReady
                : PipelineStrings.pipelineTitle,
            style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: AppSpacing.sm),
          for (final key in _keys)
            _StepRow(
              step: byKey[key] ??
                  PipelineStep(
                      key: key, state: phase == 'ready' ? 'done' : 'pending'),
              info: i,
            ),
          const SizedBox(height: AppSpacing.xs),
          SizedBox(
            height: 54,
            child: Text(
              PipelineStrings.phaseHint(phase, detail: i?.detail),
              maxLines: 3,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                fontSize: 12,
                color: phase == 'failed' ? AppColors.danger : AppColors.inkSoft,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

//_________________________________________________
class _StepRow extends StatelessWidget {
  const _StepRow({required this.step, required this.info});

  final PipelineStep step;
  final CourseStatusInfo? info;

  @override
  Widget build(BuildContext context) {
    final active = step.state == 'active';
    final done = step.state == 'done';
    final color = done
        ? AppColors.success
        : (active ? AppColors.primary : AppColors.inkFaint);
    final i = info;
    final detail = step.key == 'generating_stages' &&
            i != null &&
            (active || done) &&
            i.stagesTotal > 0
        ? ' · ${PipelineStrings.stagesProgress(i.stagesReady, i.stagesTotal)}'
        : '';
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        children: [
          SizedBox.square(
            dimension: 18,
            child: active
                ? const CircularProgressIndicator(strokeWidth: 2)
                : Icon(
                    done ? Icons.check_circle_rounded : Icons.circle_outlined,
                    size: 18,
                    color: color),
          ),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Text(
              '${PipelineStrings.stepLabel(step.key)}$detail',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                fontSize: 13,
                color: color,
                fontWeight: active ? FontWeight.w700 : FontWeight.w500,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
//_________________________________________________
// Uploads of this course in a box of constant height; the list scrolls inside it.
class _UploadList extends StatelessWidget {
  const _UploadList({required this.items, required this.onRetry});

  final List<UploadItem> items;
  final void Function(int id) onRetry;

  @override
  Widget build(BuildContext context) {
    final done = items.where((u) => u.status == UploadStatus.done).length;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          items.isEmpty
              ? PipelineStrings.filesTitle
              : '${PipelineStrings.filesTitle}: ${PipelineStrings.uploadSummary(done, items.length)}',
          style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: AppSpacing.xs),
        ClipRRect(
          borderRadius: BorderRadius.circular(AppRadius.sm),
          child: LinearProgressIndicator(
            value: items.isEmpty ? 0 : done / items.length,
            minHeight: 6,
          ),
        ),
        const SizedBox(height: AppSpacing.xs),
        _FixedBox(
          child: items.isEmpty
              ? const _EmptyHint(text: PipelineStrings.noUploads)
              : ListView(
                  children: [
                    for (final u in items)
                      ListTile(
                        dense: true,
                        contentPadding: EdgeInsets.zero,
                        leading: switch (u.status) {
                          UploadStatus.uploading => const SizedBox.square(
                              dimension: 18,
                              child: CircularProgressIndicator(strokeWidth: 2)),
                          UploadStatus.done => const Icon(
                              Icons.check_circle_rounded,
                              size: 20,
                              color: AppColors.success),
                          UploadStatus.failed => const Icon(
                              Icons.error_outline_rounded,
                              size: 20,
                              color: AppColors.danger),
                          UploadStatus.queued => const Icon(
                              Icons.schedule_rounded,
                              size: 20,
                              color: AppColors.inkFaint),
                        },
                        title: Text(u.name,
                            maxLines: 1, overflow: TextOverflow.ellipsis),
                        subtitle: Text(
                          switch (u.status) {
                            UploadStatus.queued => PipelineStrings.queued,
                            UploadStatus.uploading => PipelineStrings.uploading,
                            UploadStatus.done => PipelineStrings.uploaded,
                            UploadStatus.failed =>
                              u.error ?? PipelineStrings.failed,
                          },
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                        trailing: u.status == UploadStatus.failed
                            ? TextButton(
                                onPressed: () => onRetry(u.id),
                                child: const Text(PipelineStrings.retry))
                            : null,
                      ),
                  ],
                ),
        ),
        const SizedBox(height: AppSpacing.xs),
        const Text(
          PipelineStrings.uploadRunsInBackground,
          style: TextStyle(fontSize: 12, color: AppColors.inkSoft),
        ),
      ],
    );
  }
}
