import 'package:flutter/material.dart';

import '../constants/app_strings.dart';
import '../theme/app_colors.dart';
import '../theme/app_theme.dart';

/// Shown instead of the app when compile-time configuration is missing.
class ConfigErrorApp extends StatelessWidget {
  const ConfigErrorApp({super.key, required this.problems});

  final List<String> problems;

  @override
  Widget build(BuildContext context) => MaterialApp(
        debugShowCheckedModeBanner: false,
        theme: AppTheme.light,
        home: Scaffold(
          body: SafeArea(
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  const Icon(Icons.settings_suggest_rounded,
                      size: 48, color: AppColors.primary),
                  const SizedBox(height: 16),
                  const Text(
                    AppStrings.configTitle,
                    style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: 12),
                  for (final problem in problems) Text('• $problem'),
                  const SizedBox(height: 16),
                  const SelectableText(AppStrings.configHelp),
                ],
              ),
            ),
          ),
        ),
      );
}


