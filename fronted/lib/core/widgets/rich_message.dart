import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../constants/app_strings.dart';
import '../theme/app_tokens.dart';

const _codeFonts = ['Consolas', 'Menlo', 'Courier New', 'monospace'];

/* Renders tutor / quiz text: prose with `inline code` and **bold**, plus real code
 blocks. Code is detected in two ways: ```fenced``` blocks, and unfenced Python REPL
snippets (lines starting with `>>>`, up to the next blank line), because small models
 often forget the fences. Stateless on purpose; the only state is the copy snackbar.
*/
class RichMessage extends StatefulWidget {
  const RichMessage(this.text, {super.key, this.style, this.selectable = true});
  final String text;
  final TextStyle? style;
  final bool selectable;

  @override
  State<RichMessage> createState() => _RichMessageState();
}

class _RichMessageState extends State<RichMessage> {
  late List<_Block> _blocks;
  @override
  void initState() {
    super.initState();
    _blocks = _parse(widget.text); // Parse only once on init
  }

  @override
  void didUpdateWidget(covariant RichMessage oldWidget) {
    super.didUpdateWidget(oldWidget);
    // Only re-parse if the text actually changed
    if (oldWidget.text != widget.text) {
      _blocks = _parse(widget.text);
    }
  }

  @override
  Widget build(BuildContext context) {
    final base = DefaultTextStyle.of(context).style.merge(widget.style);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        for (final block in _blocks)
          switch (block) {
            _CodeBlock() =>
              _CodeCard(code: block.code, language: block.language),
            _TextBlock() => Padding(
                padding: const EdgeInsets.symmetric(vertical: 2),
                child: widget.selectable
                    ? SelectableText.rich(_inline(block.text, base))
                    : Text.rich(_inline(block.text, base)),
              ),
          },
      ],
    );
  }
}

sealed class _Block {}

class _TextBlock extends _Block {
  _TextBlock(this.text);
  final String text;
}

class _CodeBlock extends _Block {
  _CodeBlock(this.code, this.language);
  final String code;
  final String language;
}

List<_Block> _parse(String raw) {
  final blocks = <_Block>[];
  final fence = RegExp(r'```[ \t]*([\w+#.-]*)[^\n]*\n([\s\S]*?)(?:```|$)');
  var cursor = 0;
  for (final match in fence.allMatches(raw)) {
    _addProse(blocks, raw.substring(cursor, match.start));
    final code = (match.group(2) ?? '').trimRight();
    if (code.isNotEmpty)
      blocks.add(_CodeBlock(code, (match.group(1) ?? '').trim()));
    cursor = match.end;
  }
  _addProse(blocks, raw.substring(cursor));
  return blocks;
}

void _addProse(List<_Block> out, String segment) {
  final lines = segment.split('\n');
  final prose = <String>[];

  void flush() {
    final text = prose.join('\n').trim();
    if (text.isNotEmpty) out.add(_TextBlock(text));
    prose.clear();
  }

  var i = 0;
  while (i < lines.length) {
    if (lines[i].trimLeft().startsWith('>>>')) {
      flush();
      final code = <String>[];
      while (i < lines.length && lines[i].trim().isNotEmpty) {
        code.add(lines[i]);
        i++;
      }
      out.add(_CodeBlock(code.join('\n'), 'python'));
    } else {
      prose.add(lines[i]);
      i++;
    }
  }
  flush();
}

TextSpan _inline(String raw, TextStyle base) {
  final text = raw
      .replaceAllMapped(
          RegExp(r'^#{1,6}\s+(.+)$', multiLine: true), (m) => '**${m[1]}**')
      .replaceAllMapped(
          RegExp(r'^(\s*)[-*] ', multiLine: true), (m) => '${m[1]}• ');
  final pattern = RegExp(r'`([^`\n]+)`|\*\*([^*\n]+)\*\*');
  final spans = <InlineSpan>[];
  var cursor = 0;
  for (final match in pattern.allMatches(text)) {
    if (match.start > cursor) {
      spans.add(TextSpan(text: text.substring(cursor, match.start)));
    }
    final code = match.group(1);
    if (code != null) {
      spans.add(TextSpan(
        text: ' $code ',
        style: TextStyle(
          fontFamily: 'monospace',
          fontFamilyFallback: _codeFonts,
          fontSize: (base.fontSize ?? 15) * 0.92,
          backgroundColor: const Color(0x1A64748B),
        ),
      ));
    } else {
      spans.add(TextSpan(
        text: match.group(2),
        style: const TextStyle(fontWeight: FontWeight.w700),
      ));
    }
    cursor = match.end;
  }
  if (cursor < text.length) spans.add(TextSpan(text: text.substring(cursor)));
  return TextSpan(style: base, children: spans);
}

class _CodeCard extends StatelessWidget {
  const _CodeCard({required this.code, required this.language});

  final String code;
  final String language;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.symmetric(vertical: AppSpacing.xs),
      decoration: BoxDecoration(
        color: const Color(0xFF0F172A),
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.only(left: 12),
            child: Row(
              children: [
                Text(
                  language.isEmpty ? 'code' : language,
                  style:
                      const TextStyle(fontSize: 11, color: Color(0xFF94A3B8)),
                ),
                const Spacer(),
                IconButton(
                  tooltip: AppStrings.copy,
                  iconSize: 16,
                  visualDensity: VisualDensity.compact,
                  color: const Color(0xFF94A3B8),
                  icon: const Icon(Icons.copy_rounded),
                  onPressed: () async {
                    await Clipboard.setData(ClipboardData(text: code));
                    if (!context.mounted) return;
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(
                        content: Text(AppStrings.copied),
                        duration: Duration(seconds: 1),
                      ),
                    );
                  },
                ),
              ],
            ),
          ),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
            child: SelectableText(
              code,
              style: const TextStyle(
                fontFamily: 'monospace',
                fontFamilyFallback: _codeFonts,
                fontSize: 13,
                height: 1.45,
                color: Color(0xFFE2E8F0),
              ),
            ),
          ),
        ],
      ),
    );
  }
}
