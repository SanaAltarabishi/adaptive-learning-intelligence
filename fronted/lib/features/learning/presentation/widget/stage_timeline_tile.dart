import 'package:flutter/material.dart';

import '../../../../core/constants/app_strings.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/theme/app_tokens.dart';
import '../../../../core/widgets/status_chip.dart';
import '../../../../core/widgets/surface_card.dart';
import '../../domain/models.dart';
import '../stage_style.dart';

/// One row of the learning path: a node on the timeline rail plus a card.
class StageTimelineTile extends StatelessWidget {
  const StageTimelineTile({
    super.key,
    required this.stage,
    required this.number,
    required this.isLast,
    required this.isRecommended,
    required this.onTap,
    required this.onRetry,
  });

  final StageItem stage;
  final int number;
  final bool isLast;
  final bool isRecommended;
  final VoidCallback onTap;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final color = stage.status.color;
    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SizedBox(
            width: 40,
            child: Column(
              children: [
                _Node(stage: stage),
                if (!isLast)
                  Expanded(
                    child: Container(
                      width: 2,
                      margin: const EdgeInsets.symmetric(vertical: 4),
                      color: color.withAlpha(70),
                    ),
                  ),
              ],
            ),
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.md),
              child: Opacity(
                opacity: stage.isLocked ? 0.65 : 1,
                child: SurfaceCard(
                  onTap: onTap,
                  borderColor: isRecommended ? AppColors.primary : null,
                  child: _Body(stage: stage, number: number, onRetry: onRetry),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _Node extends StatelessWidget {
  const _Node({required this.stage});

  final StageItem stage;

  @override
  Widget build(BuildContext context) {
    final color = stage.status.color;
    return Container(
      width: 36,
      height: 36,
      decoration: BoxDecoration(
        color: stage.isLocked ? AppColors.surface : color,
        shape: BoxShape.circle,
        border: Border.all(color: color, width: 2),
      ),
      child: stage.isGenerating
          ? const Padding(
              padding: EdgeInsets.all(9),
              child: CircularProgressIndicator(strokeWidth: 2.5, color: Colors.white),
            )
          : Icon(
              stage.status.icon,
              size: 20,
              color: stage.isLocked ? color : Colors.white,
            ),
    );
  }
}

class _Body extends StatelessWidget {
  const _Body({required this.stage, required this.number, required this.onRetry});

  final StageItem stage;
  final int number;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final color = stage.status.color;
    final showProgress = stage.status == StageStatus.inProgress || stage.isMastered;
    final description = stage.description;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(
              child: Text(
                '$number. ${stage.name}',
                style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
              ),
            ),
            if (stage.dueReview)
              const StatusChip(
                label: AppStrings.reviewDue,
                color: AppColors.warning,
                icon: Icons.replay_rounded,
              ),
          ],
        ),
        if (description != null && description.isNotEmpty) ...[
          const SizedBox(height: AppSpacing.xs),
          Text(
            description,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: const TextStyle(fontSize: 13, color: AppColors.inkSoft),
          ),
        ],
        const SizedBox(height: AppSpacing.md),
        if (showProgress)
          Row(
            children: [
              Expanded(
                child: ClipRRect(
                  borderRadius: BorderRadius.circular(AppRadius.pill),
                  child: LinearProgressIndicator(
                    value: stage.pKnown.clamp(0.0, 1.0),
                    minHeight: 8,
                    color: color,
                    backgroundColor: color.withAlpha(40),
                  ),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              Text(
                '${stage.masteryPercent}%',
                style: TextStyle(
                  fontSize: 12,
                  fontWeight: FontWeight.w700,
                  color: color,
                ),
              ),
            ],
          )
        else if (stage.generationFailed)
          Row(
            children: [
              const StatusChip(
                label: AppStrings.generationFailed,
                color: AppColors.danger,
                icon: Icons.error_outline_rounded,
              ),
              const Spacer(),
              TextButton(
                onPressed: onRetry,
                child: const Text(AppStrings.retryGeneration),
              ),
            ],
          )
        else
          Align(
            alignment: Alignment.centerLeft,
            child: StatusChip(
              label: stage.status.label,
              color: color,
              busy: stage.isGenerating,
            ),
          ),
      ],
    );
  }
}


