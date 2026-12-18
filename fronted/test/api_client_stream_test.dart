import 'dart:convert';

import 'package:adaptive_learning/core/errors/api_exception.dart';
import 'package:adaptive_learning/core/networking/api_client.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

ApiClient _client(MockClient mock, {String? token = 't'}) => ApiClient(
      client: mock,
      baseUrl: 'https://api.example/api/v1',
      accessToken: () => token,
      refreshSession: () async => false,
      onSessionExpired: () async {},
    );

MockClient _chunks(List<List<int>> chunks, {int status = 200}) =>
    MockClient.streaming((request, _) async => http.StreamedResponse(
          Stream.fromIterable(chunks),
          status,
        ));

void main() {
  test('re-assembles JSON lines split across network chunks and UTF-8 bytes', () async {
    final bytes = utf8.encode('{"type":"delta","text":"héllo"}\n{"type":"done"}\n');
    final cut = bytes.indexOf(0xC3) + 1; // splits the two bytes of "é"
    final client = _chunks([
      bytes.sublist(0, 10),
      bytes.sublist(10, cut),
      bytes.sublist(cut),
    ]);
    final events = await _client(client).postJsonLines('/x', {'a': 1}).toList();
    expect(events.map((e) => e['type']), ['delta', 'done']);
    expect(events.first['text'], 'héllo');
  });

  test('sends the bearer token and surfaces safe errors for non-2xx', () async {
    String? auth;
    final mock = MockClient.streaming((request, _) async {
      auth = request.headers['Authorization'];
      return http.StreamedResponse(
        Stream.value(utf8.encode(jsonEncode({'detail': 'internal detail'}))),
        500,
      );
    });
    await expectLater(
      _client(mock).postJsonLines('/x', {}).toList(),
      throwsA(isA<ApiException>().having((e) => e.kind, 'kind', ApiErrorKind.server)),
    );
    expect(auth, 'Bearer t');
  });

  test('getEvents yields event names and ignores keep-alive comments', () async {
    final client = _chunks([
      utf8.encode('retry: 3000\nevent: ready\ndata: {}\n\n: ping\n'),
      utf8.encode('\nevent: changed\ndata: {}\n\n'),
    ]);
    expect(await _client(client).getEvents('/events').toList(), ['ready', 'changed']);
  });
}
