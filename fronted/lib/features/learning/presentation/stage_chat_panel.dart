import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/constants/app_strings.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../../../core/widgets/rich_message.dart';
import '../application/chat_controller.dart';
import '../domain/models.dart';

class StageChatPanel extends ConsumerStatefulWidget {
  const StageChatPanel({
    super.key,
    required this.conceptId,
    this.activeQuestionId,
    this.lastQuestionId,
    this.lastSelectedIndex,
    this.bannerText,
  });

  final String conceptId;
  final String? activeQuestionId;
  final String? lastQuestionId;
  final int? lastSelectedIndex;
  final String? bannerText;

  @override
  ConsumerState<StageChatPanel> createState() => _StageChatPanelState();
}

class _StageChatPanelState extends ConsumerState<StageChatPanel> {
  final _input = TextEditingController();
  final _scroll = ScrollController();

  @override
  void dispose() {
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _send(String text) {
    if (text.trim().isEmpty) return;
    _input.clear();
    ref.read(chatControllerProvider(widget.conceptId).notifier).send(
          text,
          activeQuestionId: widget.activeQuestionId,
          lastQuestionId: widget.lastQuestionId,
          lastSelectedIndex: widget.lastSelectedIndex,
        );
  }

  bool get _nearBottom =>
      !_scroll.hasClients || _scroll.position.maxScrollExtent - _scroll.offset < 96;

  /// Follows new content only while the student is already at the bottom, so reading earlier
  /// messages is never interrupted. Streaming growth jumps (no animation queue-up).
  void _scrollToEnd({required bool animate}) {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !_scroll.hasClients) return;
      final end = _scroll.position.maxScrollExtent;
      if (animate) {
        _scroll.animateTo(end,
            duration: const Duration(milliseconds: 220), curve: Curves.easeOut);
      } else {
        _scroll.jumpTo(end);
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final provider = chatControllerProvider(widget.conceptId);
    ref.listen<ChatState>(provider, (previous, next) {
      final grew = previous?.messages.length != next.messages.length;
      final lastIsUser = next.messages.isNotEmpty && next.messages.last.isUser;
      if (grew && lastIsUser) {
        _scrollToEnd(animate: true); // the student's own message: always follow
      } else if (_nearBottom && (grew || next.streaming || previous?.sending != next.sending)) {
        _scrollToEnd(animate: !next.streaming);
      }
    });
    final chat = ref.watch(provider);

    return Column(
      children: [
        if (widget.bannerText != null)
          Container(
            width: double.infinity,
            margin: const EdgeInsets.fromLTRB(AppSpacing.lg, 0, AppSpacing.lg, AppSpacing.xs),
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md, vertical: AppSpacing.xs),
            decoration: BoxDecoration(
              color: AppColors.primarySoft,
              borderRadius: BorderRadius.circular(AppRadius.sm),
            ),
            child: Text(
              widget.bannerText!,
              style: const TextStyle(fontSize: 12, color: AppColors.primary),
            ),
          ),
        Expanded(
          child: chat.messages.isEmpty
              ? _EmptyChat(onSuggestion: _send)
              : ListView.builder(
                  controller: _scroll,
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.lg,
                    vertical: AppSpacing.sm,
                  ),
                  itemCount: chat.messages.length + (chat.sending && !chat.streaming ? 1 : 0),
                  itemBuilder: (_, index) => index == chat.messages.length
                      ? const _TypingBubble()
                      : RepaintBoundary(
                          child: _Bubble(
                            key: ValueKey('${index}_${chat.messages[index].isStreaming}'),
                            message: chat.messages[index],
                            onRetry: chat.messages[index].isError &&
                                    index == chat.messages.length - 1 &&
                                    !chat.sending
                                ? () => ref.read(provider.notifier).retry()
                                : null,
                          ),
                        ),
                ),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.lg,
            AppSpacing.sm,
            AppSpacing.lg,
            AppSpacing.sm,
          ),
          child: Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _input,
                  enabled: !chat.sending,
                  textInputAction: TextInputAction.send,
                  onSubmitted: _send,
                  decoration: const InputDecoration(
                    hintText: AppStrings.chatPlaceholder,
                  ),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              if (chat.sending)
                IconButton.filledTonal(
                  tooltip: AppStrings.chatStop,
                  onPressed: () => ref.read(provider.notifier).stop(),
                  icon: const Icon(Icons.stop_rounded),
                )
              else
                IconButton.filled(
                  onPressed: () => _send(_input.text),
                  icon: const Icon(Icons.arrow_upward_rounded),
                ),
            ],
          ),
        ),
      ],
    );
  }
}

class _EmptyChat extends StatelessWidget {
  const _EmptyChat({required this.onSuggestion});

  final ValueChanged<String> onSuggestion;

  @override
  Widget build(BuildContext context) => Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(AppSpacing.xl),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.forum_outlined, size: 40, color: AppColors.inkFaint),
              const SizedBox(height: AppSpacing.md),
              const Text(
                AppStrings.chatEmptyTitle,
                style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: AppSpacing.xs),
              const Text(
                AppStrings.chatEmptyHint,
                textAlign: TextAlign.center,
                style: TextStyle(color: AppColors.inkSoft),
              ),
              const SizedBox(height: AppSpacing.lg),
              Wrap(
                spacing: AppSpacing.sm,
                runSpacing: AppSpacing.sm,
                alignment: WrapAlignment.center,
                children: [
                  for (final suggestion in AppStrings.chatSuggestions)
                    ActionChip(
                      label: Text(suggestion),
                      onPressed: () => onSuggestion(suggestion),
                    ),
                ],
              ),
            ],
          ),
        ),
      );
}

class _Bubble extends StatelessWidget {
  const _Bubble({super.key, required this.message, this.onRetry});

  final ChatMessage message;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    final mine = message.isUser;
    final background = mine
        ? AppColors.primary
        : message.isError
            ? const Color(0xFFFEE4E2)
            : AppColors.surface;
    final foreground = mine ? Colors.white : AppColors.ink;

    return Align(
      alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: AppSpacing.xs),
        padding: const EdgeInsets.all(AppSpacing.md),
        constraints: const BoxConstraints(maxWidth: 520),
        decoration: BoxDecoration(
          color: background,
          borderRadius: BorderRadius.circular(AppRadius.md),
          border: mine ? null : Border.all(color: AppColors.border),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            mine
                ? SelectableText(message.content, style: TextStyle(color: foreground))
                : RichMessage(
                    message.content,
                    style: TextStyle(color: foreground),
                    selectable: !message.isStreaming, // plain Text is cheaper while tokens arrive
                  ),
            if (onRetry != null)
              TextButton.icon(
                onPressed: onRetry,
                icon: const Icon(Icons.refresh_rounded, size: 18),
                label: const Text(AppStrings.chatRetry),
              ),
            if (message.sources.isNotEmpty) ...[
              const SizedBox(height: AppSpacing.sm),
              Wrap(
                spacing: AppSpacing.xs,
                runSpacing: AppSpacing.xs,
                children: [
                  for (final source in message.sources) _SourceChip(source: source),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _SourceChip extends StatelessWidget {
  const _SourceChip({required this.source});

  final SourceRef source;

  @override
  Widget build(BuildContext context) {
    final heading = source.headingPath.isEmpty ? '' : ' ${source.headingPath.last}';
    final page = source.page == null ? '' : ' · p.${source.page}';
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: AppColors.primarySoft,
        borderRadius: BorderRadius.circular(AppRadius.pill),
      ),
      child: Text(
        '[${source.index}]$heading$page',
        style: const TextStyle(fontSize: 11, color: AppColors.primary),
      ),
    );
  }
}

class _TypingBubble extends StatelessWidget {
  const _TypingBubble();

  @override
  Widget build(BuildContext context) => const Align(
        alignment: Alignment.centerLeft,
        child: Padding(
          padding: EdgeInsets.symmetric(vertical: AppSpacing.sm),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              SizedBox.square(
                dimension: 14,
                child: CircularProgressIndicator(strokeWidth: 2),
              ),
              SizedBox(width: AppSpacing.sm),
              Text(
                AppStrings.chatThinking,
                style: TextStyle(color: AppColors.inkSoft),
              ),
            ],
          ),
        ),
      );
}

