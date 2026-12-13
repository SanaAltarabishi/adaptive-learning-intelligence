import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/logging/app_logger.dart';
import '../../../core/providers.dart';
import '../domain/models.dart';

/// The learning path of one course (argument = course id).
/// While any stage is still being generated it re-checks the API every few seconds,
/// so a stage flips to "ready" on screen by itself.
final stageMapProvider = AsyncNotifierProvider.autoDispose
    .family<StageMapController, StageMap, String>(StageMapController.new);

class StageMapController extends AutoDisposeFamilyAsyncNotifier<StageMap, String> {
  static const _tag = 'StageMap';
  static const _pollEvery = Duration(seconds: 5);
  static const _pollAfterError = Duration(seconds: 12);

  Timer? _timer;
  var _alive = true;

  @override
  Future<StageMap> build(String arg) async {
    _alive = true;
    ref.onDispose(() {
      _alive = false;
      _timer?.cancel();
    });
    final map = await ref.read(learningRepositoryProvider).stageMap(arg);
    _log(map);
    _schedulePoll(map.needsPolling);
    return map;
  }

  Future<void> retryStage(String conceptId) async {
    await ref.read(learningRepositoryProvider).retryStage(conceptId);
    await _silentRefresh();
  }

  void _schedulePoll(bool needed, {Duration delay = _pollEvery}) {
    _timer?.cancel();
    if (!needed || !_alive) return;
    _timer = Timer(delay, _silentRefresh);
  }

  /// Refreshes without flipping the UI into a loading state.
  Future<void> _silentRefresh() async {
    try {
      final map = await ref.read(learningRepositoryProvider).stageMap(arg);
      if (!_alive) return;
      _log(map);
      state = AsyncData(map);
      _schedulePoll(map.needsPolling);
    } on Object catch (error) {
      AppLog.w(_tag, 'background refresh failed', error: error);
      _schedulePoll(true, delay: _pollAfterError);
    }
  }

  void _log(StageMap map) {
    final summary = map.stages
        .map((s) => '${s.order}:${s.status.name}/${s.contentStatus.name}')
        .join(' ');
    AppLog.d(_tag,
        'mastered ${map.masteredCount}/${map.total} · recommended=${map.recommendedType} · $summary');
  }
}
