import 'package:flutter/material.dart';
import '../../../core/constants/app_strings.dart';
import '../../../core/theme/app_colors.dart';
import '../domain/models.dart';

/// Visual language of a stage status, defined once and used everywhere.
extension StageStatusStyle on StageStatus {
  Color get color => switch (this) {
        StageStatus.locked => AppColors.inkFaint,
        StageStatus.available => AppColors.primary,
        StageStatus.inProgress => AppColors.warning,
        StageStatus.mastered => AppColors.success,
        StageStatus.preparing => AppColors.info,
      };

  IconData get icon => switch (this) {
        StageStatus.locked => Icons.lock_rounded,
        StageStatus.available => Icons.play_arrow_rounded,
        StageStatus.inProgress => Icons.play_arrow_rounded,
        StageStatus.mastered => Icons.check_rounded,
        StageStatus.preparing => Icons.hourglass_top_rounded,
      };

  String get label => switch (this) {
        StageStatus.locked => AppStrings.statusLocked,
        StageStatus.available => AppStrings.statusAvailable,
        StageStatus.inProgress => AppStrings.statusInProgress,
        StageStatus.mastered => AppStrings.statusMastered,
        StageStatus.preparing => AppStrings.statusPreparing,
      };
}

extension CourseStatusStyle on CourseStatus {
  Color get color => switch (this) {
        CourseStatus.ready => AppColors.success,
        CourseStatus.failed => AppColors.danger,
        CourseStatus.processing => AppColors.info,
        CourseStatus.empty => AppColors.inkSoft,
      };

  IconData get icon => switch (this) {
        CourseStatus.ready => Icons.check_circle_rounded,
        CourseStatus.failed => Icons.error_outline_rounded,
        CourseStatus.processing => Icons.hourglass_top_rounded,
        CourseStatus.empty => Icons.upload_file_rounded,
      };

  String get label => switch (this) {
        CourseStatus.ready => AppStrings.courseReady,
        CourseStatus.failed => AppStrings.courseFailed,
        CourseStatus.processing => AppStrings.courseProcessing,
        CourseStatus.empty => AppStrings.courseEmpty,
      };
}


