import 'dart:async';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/logging/app_logger.dart';
import '../../../core/providers.dart';
import '../../auth/application/session_controller.dart';
import '../domain/models.dart';

final stageMapProvider = AsyncNotifierProvider.autoDispose
    .family<StageMapController, StageMap, String>(StageMapController.new);

/// Stage map for one course.
///
/// Updates are pushed by the server (server-sent events, driven by database NOTIFY when the
/// worker finishes something), so the app no longer polls while a stage generates. If the
/// event stream is unavailable the controller falls back to the old 5 s polling; while the
/// stream is healthy a slow safety refresh only covers a missed event.
class StageMapController extends AutoDisposeFamilyAsyncNotifier<StageMap, String> {
  static const _tag = 'StageMap';
  static const _pollEvery = Duration(seconds: 5);
  static const _safetyPoll = Duration(seconds: 30);
  static const _pollAfterError = Duration(seconds: 12);
  static const _reconnectMin = Duration(seconds: 1);
  static const _reconnectMax = Duration(seconds: 30);

  Timer? _timer;
  Timer? _reconnectTimer;
  StreamSubscription<String>? _events;
  var _eventsHealthy = false;
  var _reconnectDelay = _reconnectMin;
  var _alive = true;
  var _retrying = false;
  var _needsPolling = false;
  var _refreshing = false;

  @override
  Future<StageMap> build(String arg) async {
    ref.watch(sessionControllerProvider.select((s) => s.valueOrNull?.id));
    _alive = true;
    ref.onDispose(() {
      _alive = false;
      _timer?.cancel();
      _reconnectTimer?.cancel();
      _events?.cancel();
    });
    final map = await ref.read(learningRepositoryProvider).stageMap(arg);
    _log(map);
    _needsPolling = map.needsPolling;
    _connectEvents();
    _schedulePoll();
    return map;
  }

  Future<void> retryStage(String conceptId) async {
    if (_retrying) return;
    _retrying = true;
    final before = state;
    final current = state.valueOrNull;
    if (current != null) {
      // Instant feedback: the stage shows "preparing" immediately, not after the round trip.
      state = AsyncData(current.withStageQueued(conceptId));
      _needsPolling = true;
    }
    try {
      await ref.read(learningRepositoryProvider).retryStage(conceptId);
      await _silentRefresh();
    } on Object {
      if (_alive) {
        state = before; // the request failed: show the real state again
        _needsPolling = before.valueOrNull?.needsPolling ?? false;
      }
      rethrow;
    } finally {
      _retrying = false;
    }
  }

  void _connectEvents() {
    if (!_alive || _events != null) return;
    _events = ref.read(learningRepositoryProvider).courseEvents(arg).listen(
      (event) {
        _eventsHealthy = true;
        _reconnectDelay = _reconnectMin;
        _silentRefresh();
      },
      onError: (Object error) {
        AppLog.w(_tag, 'event stream failed', error: error);
        _eventsLost(retryIn: _nextReconnectDelay());
      },
      onDone: () => _eventsLost(retryIn: _reconnectMin), // server rotates the stream
      cancelOnError: true,
    );
  }

  Duration _nextReconnectDelay() {
    final delay = _reconnectDelay;
    final doubled = _reconnectDelay * 2;
    _reconnectDelay = doubled > _reconnectMax ? _reconnectMax : doubled;
    return delay;
  }

  void _eventsLost({required Duration retryIn}) {
    _events = null;
    _eventsHealthy = false;
    if (!_alive) return;
    _schedulePoll(); // polling takes over until the stream is back
    _reconnectTimer?.cancel();
    _reconnectTimer = Timer(retryIn, _connectEvents);
  }

  void _schedulePoll({Duration? delay}) {
    _timer?.cancel();
    if (!_needsPolling || !_alive) return;
    _timer = Timer(delay ?? (_eventsHealthy ? _safetyPoll : _pollEvery), _silentRefresh);
  }

  Future<void> _silentRefresh() async {
    if (_refreshing || !_alive) return; // one request at a time; bursts coalesce
    _refreshing = true;
    try {
      final map = await ref.read(learningRepositoryProvider).stageMap(arg);
      if (!_alive) return;
      _log(map);
      _needsPolling = map.needsPolling;
      state = AsyncData(map);
      _schedulePoll();
    } on Object catch (error) {
      AppLog.w(_tag, 'background refresh failed', error: error);
      _schedulePoll(delay: _pollAfterError);
    } finally {
      _refreshing = false;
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

