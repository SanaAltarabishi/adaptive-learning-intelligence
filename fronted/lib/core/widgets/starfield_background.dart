import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../theme/app_colors.dart';

/// Soft decorative dots on the app's own light canvas. Static (never repaints) and wrapped in
/// a RepaintBoundary, so it costs one raster pass. It follows the theme: the login screen no
/// longer turns into a dark island with dark text on it.
class StarfieldBackground extends StatelessWidget {
  const StarfieldBackground({super.key, this.child});
  final Widget? child;

  @override
  Widget build(BuildContext context) {
    return Stack(
      children: [
        const Positioned.fill(
          child: RepaintBoundary(
            child: CustomPaint(painter: _DotsPainter()),
          ),
        ),
        if (child != null) child!,
      ],
    );
  }
}

class _DotsPainter extends CustomPainter {
  const _DotsPainter();

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()..color = AppColors.primary.withAlpha(36);
    final random = math.Random(42); // fixed seed: dots never jump around
    for (var i = 0; i < 60; i++) {
      canvas.drawCircle(
        Offset(random.nextDouble() * size.width, random.nextDouble() * size.height),
        random.nextDouble() * 1.6 + 0.6,
        paint,
      );
    }
  }

  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}
