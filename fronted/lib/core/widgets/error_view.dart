import 'package:flutter/material.dart';
import '../constants/app_strings.dart';
import '../theme/app_colors.dart';
import '../theme/app_tokens.dart';

class ErrorView extends StatelessWidget {
  const ErrorView(
      {super.key, required this.message, this.details, this.onRetry});

  final String message;
  final String? details;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) => Center(
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.xl),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(Icons.cloud_off_rounded,
                    size: 44, color: AppColors.inkFaint),
                const SizedBox(height: AppSpacing.md),
                Text(message, textAlign: TextAlign.center),
                if (details != null) ...[
                  const SizedBox(height: AppSpacing.sm),
                  SelectableText(
                    details!,
                    textAlign: TextAlign.center,
                    style:
                        const TextStyle(fontSize: 12, color: AppColors.inkSoft),
                  ),
                ],
                if (onRetry != null) ...[
                  const SizedBox(height: AppSpacing.md),
                  TextButton(
                      onPressed: onRetry, child: const Text(AppStrings.retry)),
                ],
              ],
            ),
          ),
        ),
      );
}
