import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:webview_flutter/webview_flutter.dart';

void openServer(BuildContext context, Uri url) => Navigator.of(
  context,
).push(MaterialPageRoute(builder: (_) => Dashboard(url)));

class Dashboard extends StatefulWidget {
  final Uri url;
  const Dashboard(this.url, {super.key});
  @override
  State<Dashboard> createState() => _DashboardState();
}

class _DashboardState extends State<Dashboard> {
  late final WebViewController browser;
  String? error;
  @override
  void initState() {
    super.initState();
    browser = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..setNavigationDelegate(
        NavigationDelegate(
          onNavigationRequest: (req) {
            final u = Uri.tryParse(req.url);
            final own = u != null &&
                u.scheme == widget.url.scheme &&
                u.host == widget.url.host &&
                u.port == widget.url.port;
            if (own && u.path.startsWith('/dl/')) {
              // Files from agents and exported chats: signed, short-lived
              // links the phone's browser can download.
              launchUrl(u, mode: LaunchMode.externalApplication);
              return NavigationDecision.prevent;
            }
            return own ? NavigationDecision.navigate : NavigationDecision.prevent;
          },
          onWebResourceError: (e) {
            if (mounted && e.isForMainFrame != false) {
              setState(() => error = e.description);
            }
          },
        ),
      )
      ..loadRequest(widget.url);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: Text(widget.url.authority),
      actions: [
        IconButton(
          tooltip: 'Reconnect',
          icon: const Icon(Icons.refresh),
          onPressed: () {
            setState(() => error = null);
            browser.loadRequest(widget.url);
          },
        ),
      ],
    ),
    body: error == null
        ? SafeArea(child: WebViewWidget(controller: browser))
        : Padding(
            padding: const EdgeInsets.all(24),
            child: Text(
              'Server unavailable. Check Tailscale and reconnect.\n\n$error',
            ),
          ),
  );
}
