import 'dart:convert';

import 'package:adaptive_learning/core/constants/app_strings.dart';
import 'package:adaptive_learning/core/errors/api_exception.dart';
import 'package:adaptive_learning/core/networking/api_client.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  test('refreshes an expired token and retries a safe GET once', () async {
    var token = 'expired-token';
    var requestCount = 0;
    var expiredSessionCalls = 0;
    final client = ApiClient(
      client: MockClient((request) async {
        requestCount++;
        if (requestCount == 1) {
          expect(request.headers['authorization'], 'Bearer expired-token');
          return http.Response('', 401);
        }
        expect(request.headers['authorization'], 'Bearer fresh-token');
        return http.Response(jsonEncode({'id': 'user-id'}), 200);
      }),
      baseUrl: 'https://api.example/api/v1',
      accessToken: () => token,
      refreshSession: () async {
        token = 'fresh-token';
        return true;
      },
      onSessionExpired: () async {
        expiredSessionCalls++;
      },
    );

    final response = await client.get('/auth/me') as Map<String, dynamic>;

    expect(response['id'], 'user-id');
    expect(requestCount, 2);
    expect(expiredSessionCalls, 0);
  });

  test('does not retry a non-idempotent POST after server failure', () async {
    var requestCount = 0;
    final client = ApiClient(
      client: MockClient((_) async {
        requestCount++;
        return http.Response(
          jsonEncode({'detail': 'internal detail'}),
          503,
          headers: {'retry-after': '0'},
        );
      }),
      baseUrl: 'https://api.example/api/v1',
      accessToken: () => null,
      refreshSession: () async => false,
      onSessionExpired: () async {},
    );

    await expectLater(
      client.post('/quiz/session/answer', {'selected_index': 1}),
      throwsA(
        isA<ApiException>()
            .having((error) => error.statusCode, 'statusCode', 503)
            .having(
              (error) => error.message,
              'message',
              AppStrings.errServer,
            ),
      ),
    );
    expect(requestCount, 1);
  });

  test('preserves the session when token refresh is temporarily unavailable',
      () async {
    var sessionExpiryCalls = 0;
    final client = ApiClient(
      client: MockClient((_) async => http.Response('', 401)),
      baseUrl: 'https://api.example/api/v1',
      accessToken: () => 'expired-token',
      refreshSession: () async {
        throw const ApiException('Auth service unavailable');
      },
      onSessionExpired: () async {
        sessionExpiryCalls++;
      },
    );

    await expectLater(
      client.get('/auth/me'),
      throwsA(isA<ApiException>()),
    );
    expect(sessionExpiryCalls, 0);
  });
}
