import 'package:flutter/widgets.dart';
import 'dart:js_interop';

@JS('location.assign')
external void _navigate(JSString address);

void openServer(BuildContext context, Uri url) =>
    _navigate(url.toString().toJS);
