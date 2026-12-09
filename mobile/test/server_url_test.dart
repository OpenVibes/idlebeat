import 'package:agent_manager/server_url.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('accepts tailnet addresses and rejects external origins', () {
    expect(tailnetServer('100.64.0.1').toString(), 'http://100.64.0.1:8840/');
    expect(tailnetServer('100.127.1.2:9999')?.port, 9999);
    for (final address in [
      '100.128.0.1',
      '192.168.0.1',
      '100.64.0.1@evil.com',
      '100.65.3.4/path',
    ]) {
      expect(tailnetServer(address), isNull);
    }
  });
}
