
import 'package:flutter/material.dart';

abstract final class AppColors {
  // Background
  static const canvas = Color(0xFFFAF8F5);
  static const surface = Color(0xFFFFFFFF);
  static const border = Color(0xFFEAE5DF);

  // Typography
  static const ink = Color(0xFF262330);
  static const inkSoft = Color(0xFF77717F);
  static const inkFaint = Color(0xFFA9A3AE);

  // Primary: Royal Violet
  static const primary = Color(0xFF7950B8);
  static const primarySoft = Color(0xFFEDE5F7);

  // Semantic colors
  static const success = Color(0xFF269B62);
  static const warning = Color(0xFFE9B923);
  static const danger = Color(0xFFE63946);
  static const info = Color(0xFF3568D4);

  // Rainbow accents
  static const red = Color(0xFFE63946);
  static const orange = Color(0xFFF47721);
  static const yellow = Color(0xFFE9B923);
  static const green = Color(0xFF269B62);
  static const teal = Color(0xFF159C9A);
  static const blue = Color(0xFF3568D4);
  static const purple = Color(0xFF7950B8);
  static const pink = Color(0xFFC13D87);

  static const _tints = [
    red,
    orange,
    yellow,
    green,
    teal,
    blue,
    purple,
    pink,
  ];

  static Color tint(int index) =>
      _tints[index % _tints.length];
}
