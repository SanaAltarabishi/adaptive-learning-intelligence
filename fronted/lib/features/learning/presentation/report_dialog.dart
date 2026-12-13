import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/errors/api_exception.dart';
import '../../../core/providers.dart';

Future<void> showReportDialog(
  BuildContext context,
  WidgetRef ref,
  String questionId,
) async {
  String reason = 'wrong_answer';
  final note = TextEditingController();
  const reasons = {
    'wrong_answer': 'الإجابة الصحيحة خاطئة',
    'unclear': 'السؤال غير واضح',
    'off_topic': 'خارج موضوع المرحلة',
    'other': 'سبب آخر',
  };
  try {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setState) => AlertDialog(
          title: const Text('الإبلاغ عن مشكلة في السؤال'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              DropdownButton<String>(
                value: reason,
                isExpanded: true,
                items: [
                  for (final entry in reasons.entries)
                    DropdownMenuItem(
                      value: entry.key,
                      child: Text(entry.value),
                    ),
                ],
                onChanged: (value) => setState(() => reason = value ?? reason),
              ),
              TextField(
                controller: note,
                maxLength: 500,
                decoration:
                    const InputDecoration(hintText: 'ملاحظات (اختياري)'),
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: const Text('إلغاء'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('إرسال'),
            ),
          ],
        ),
      ),
    );
    if (ok != true || !context.mounted) return;
    await ref.read(learningRepositoryProvider).report(
          questionId,
          reason,
          note.text.trim().isEmpty ? null : note.text.trim(),
        );
    if (context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('شكراً، تم استلام البلاغ')),
      );
    }
  } on ApiException catch (error) {
    if (context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(error.message)),
      );
    }
  } finally {
    note.dispose();
  }
}
