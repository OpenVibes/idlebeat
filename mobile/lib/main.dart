import 'server_url.dart';
import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'dashboard.dart' if (dart.library.js_interop) 'dashboard_web.dart';

void main() => runApp(
  MaterialApp(
    title: 'Agent Manager',
    theme: ThemeData(
      colorSchemeSeed: const Color(0xff83c4a4),
      brightness: Brightness.dark,
    ),
    home: const Hosts(),
  ),
);

class Hosts extends StatefulWidget {
  const Hosts({super.key});
  @override
  State<Hosts> createState() => _HostsState();
}

class _HostsState extends State<Hosts> {
  final controller = TextEditingController();
  final prefs = SharedPreferencesAsync();
  List<String> hosts = [];
  String? error;
  bool ready = false;
  @override
  void initState() {
    super.initState();
    prefs
        .getStringList('servers')
        .then((saved) {
          if (mounted) {
            setState(() {
              hosts = saved ?? [];
              ready = true;
            });
          }
        })
        .catchError((Object e) {
          if (mounted) {
            setState(() {
              ready = true;
              error = 'Could not load saved servers';
            });
          }
        });
  }

  @override
  void dispose() {
    controller.dispose();
    super.dispose();
  }

  Future<void> save(List<String> values) async {
    await prefs.setStringList('servers', values);
    if (mounted) setState(() => hosts = values);
  }

  Future<void> connect() async {
    final uri = tailnetServer(controller.text);
    if (uri == null) {
      setState(() => error = 'Use a Tailscale IPv4 address and optional port.');
      return;
    }
    if (!hosts.contains(uri.toString())) await save([...hosts, uri.toString()]);
    if (!mounted) return;
    setState(() => error = null);
    controller.clear();
    openServer(context, uri);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Agent Manager')),
    body: ListView(
      padding: const EdgeInsets.all(22),
      children: [
        Text('Servers', style: Theme.of(context).textTheme.headlineLarge),
        const SizedBox(height: 16),
        for (final host in hosts)
          ListTile(
            leading: const Icon(Icons.dns_outlined),
            title: Text(Uri.parse(host).authority),
            onTap: () => openServer(context, Uri.parse(host)),
            trailing: IconButton(
              tooltip: 'Forget server',
              icon: const Icon(Icons.close),
              onPressed: () => save(hosts.where((h) => h != host).toList()),
            ),
          ),
        const SizedBox(height: 18),
        TextField(
          controller: controller,
          keyboardType: TextInputType.url,
          decoration: InputDecoration(
            labelText: 'Tailscale address',
            hintText: '100.x.y.z:8840',
            errorText: error,
          ),
          onSubmitted: (_) {
            if (ready) connect();
          },
        ),
        const SizedBox(height: 12),
        FilledButton(
          onPressed: ready ? connect : null,
          child: const Text('Connect'),
        ),
      ],
    ),
  );
}
