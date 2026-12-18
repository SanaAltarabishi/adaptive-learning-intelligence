import 'package:flutter/material.dart';

abstract final class AppColors {
  // Background
  static const canvas = Color(0xFFF8FAFD);
  static const surface = Color(0xFFFFFFFF);
  static const border = Color(0xFFE8ECF2);

  // Typography
  static const ink = Color(0xFF253247);
  static const inkSoft = Color(0xFF788397);
  static const inkFaint = Color(0xFFAAB3C0);

  // Primary
  static const primary = Color(0xFF168BFF);
  static const primarySoft = Color(0xFFE3F1FF);

  // Rainbow accents
  static const red = Color(0xFFF52D3A);
  static const yellow = Color(0xFFFFD600);
  static const cyan = Color(0xFF00B8D9);
  static const turquoise = Color(0xFF00D5C8);
  static const blue = Color(0xFF168BFF);

  // AI
  static const ai = Color(0xFF00B8D9);
  static const aiSoft = Color(0xFFE0F8FC);

  // Semantic colors
  static const success = Color(0xFF65A91F);
  static const successSoft = Color(0xFFEDF7D9);

  static const warning = Color(0xFFFFB900);
  static const warningSoft = Color(0xFFFFF5CC);

  static const danger = Color(0xFFE53945);
  static const dangerSoft = Color(0xFFFFE5E7);

  static const info = Color(0xFF168BFF);
  static const infoSoft = Color(0xFFE3F1FF);

  // Soft accent backgrounds
  static const _tints = [
    Color(0xFFE3F1FF),
    Color(0xFFE0F8FC),
    Color(0xFFFFF5CC),
    Color(0xFFFFE5E7),
    Color(0xFFE0F7F4),
    Color(0xFFE8ECF2),
  ];

  static Color tint(int index) => _tints[index.abs() % _tints.length];
}
