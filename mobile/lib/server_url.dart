Uri? tailnetServer(String input) {
  final value = input.trim();
  final url = Uri.tryParse(value.contains('://') ? value : 'http://$value');
  if (url == null ||
      !['https', 'http'].contains(url.scheme) ||
      url.userInfo.isNotEmpty ||
      url.hasQuery ||
      url.hasFragment ||
      !['', '/'].contains(url.path)) {
    return null;
  }
  final parts = url.host.split('.');
  if (parts.length != 4 || parts.first != '100') return null;
  for (final part in parts) {
    final n = int.tryParse(part);
    if (n == null || n < 0 || n > 255 || n.toString() != part) return null;
  }
  if (int.parse(parts[1]) < 64 || int.parse(parts[1]) > 127) return null;
  final port = url.hasPort ? url.port : 8840;
  if (port < 1 || port > 65535) return null;
  return url.replace(port: port, path: '/');
}
