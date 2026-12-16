import 'package:flutter/material.dart';

import '../theme/app_colors.dart';

class ProgressRing extends StatelessWidget {
  const ProgressRing({
    super.key,
    required this.value,
    this.size = 88,
    this.strokeWidth = 9,
    this.child,
  });

  final double value;
  final double size;
  final double strokeWidth;
  final Widget? child;

  @override
  Widget build(BuildContext context) => SizedBox.square(
        dimension: size,
        child: Stack(
          alignment: Alignment.center,
          children: [
            SizedBox.square(
              dimension: size,
              child: CircularProgressIndicator(
                value: value.clamp(0.0, 1.0),
                strokeWidth: strokeWidth,
                strokeCap: StrokeCap.round,
                backgroundColor: AppColors.border,
                color: AppColors.primary,
              ),
            ),
            if (child != null) child!,
          ],
        ),
      );
}


