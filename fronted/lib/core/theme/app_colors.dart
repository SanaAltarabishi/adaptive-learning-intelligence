
import 'package:flutter/material.dart';

abstract final class AppColors {
  // Warm neutral foundation
  static const canvas = Color(0xFFFAF8F4);
  static const surface = Color(0xFFFFFFFF);
  static const border = Color(0xFFECE8E0);

  // Typography
  static const ink = Color(0xFF292D28);
  static const inkSoft = Color(0xFF777970);
  static const inkFaint = Color(0xFFA6A49C);

  // Primary: Forest Green
  static const primary = Color(0xFF315C48);
  static const primarySoft = Color(0xFFE8EFE8);

  // Semantic colors
  static const success = Color(0xFF66866B);
  static const warning = Color(0xFFD49A65);
  static const danger = Color(0xFFB76E59);
  static const info = Color(0xFF8A9275);

  // Additional accents
  static const sage = Color(0xFFB7C5B0);
  static const cream = Color(0xFFF3EEE4);
  static const terracotta = Color(0xFFB97860);
  static const gold = Color(0xFFC5A36B);

  static const _tints = [
    Color(0xFFE8EFE8),
    Color(0xFFF3EEE4),
    Color(0xFFF4E5DC),
    Color(0xFFECEBDD),
    Color(0xFFF0E9E1),
  ];

  static Color tint(int index) =>
      _tints[index % _tints.length];
}
