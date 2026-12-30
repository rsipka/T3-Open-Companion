# Sources for the offline notice bundle

The build reads installed wheel notices and operating system package copyrights.
These files supplement them where wheels or runtime binaries omit standalone texts.
Review these sources when changing packaging dependencies.

- [pySerial 3.5](https://github.com/pyserial/pyserial/blob/v3.5/LICENSE.txt) and
  [PyWinRT](https://github.com/pywinrt/pywinrt/blob/main/LICENSE) supply the serial
  and Windows Bluetooth notices.
- GPL-3 and LGPL-3 come from Ubuntu's `/usr/share/common-licenses`.
  [Qt 6.12's attribution index](https://doc.qt.io/qt-6.12/licenses-used-in-qt.html)
  supplies the copyright and license blocks in `Qt-6.12-attributions.txt`.
  To refresh, follow the qt, qtcore, qtdbus, qtgui, qtimageformats, qtnetwork,
  qttestlib and qtwaylandcompositor attribution links in filename order.
  Keep each heading, source link, preformatted block and SPDX license label.
  This includes optional components. Check the actual Qt libraries in
  `pyside6-essentials/native-files.txt` against the index.
- [ICU 73](https://github.com/unicode-org/icu/blob/release-73-2/icu4c/LICENSE),
  [OpenSSL 3](https://github.com/openssl/openssl/blob/openssl-3.0/LICENSE.txt)
  and [libffi](https://github.com/libffi/libffi/blob/v3.4.4/LICENSE) accompany
  the Qt and Python runtime notices.
- The [AppImage runtime](https://github.com/AppImage/type2-runtime/blob/20251108/LICENSE)
  lists [musl](https://github.com/ifduyue/musl/blob/master/COPYRIGHT),
  [libfuse](https://github.com/libfuse/libfuse/blob/master/LGPL2.txt),
  [squashfuse](https://github.com/vasi/squashfuse/blob/master/LICENSE),
  [zstd](https://github.com/facebook/zstd/blob/dev/LICENSE) and zlib
  (the license header of Ubuntu's `/usr/include/zlib.h`).
