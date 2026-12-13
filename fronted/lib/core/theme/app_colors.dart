import 'package:flutter/material.dart';

abstract final class AppColors {
  static const canvas = Color(0xFFF6F7FB);
  static const surface = Colors.white;
  static const border = Color(0xFFE4E7EC);

  static const ink = Color(0xFF101828);
  static const inkSoft = Color(0xFF667085);
  static const inkFaint = Color(0xFF98A2B3);

  static const primary = Color(0xFF4F46E5);
  static const primarySoft = Color(0xFFEEF0FF);

  static const success = Color(0xFF12B76A);
  static const warning = Color(0xFFF79009);
  static const danger = Color(0xFFD92D20);
  static const info = Color(0xFF2E90FA);

  /// Soft tints used for avatars / icon tiles so lists have a little rhythm.
  static const _tints = [
    Color(0xFFE0E7FF),
    Color(0xFFD1FADF),
    Color(0xFFFEF0C7),
    Color(0xFFFFE4E8),
    Color(0xFFD0F0FD),
  ];
  static Color tint(int index) => _tints[index % _tints.length];
}
