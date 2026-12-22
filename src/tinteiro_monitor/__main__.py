"""Entry point: tinteiro-monitor [--tray] [--selftest] [--version]."""
import argparse
import os
import sys

from . import APP_ID, APP_NAME, APP_RDNS, __version__


def main(argv=None):
    ap = argparse.ArgumentParser(prog=APP_ID, description=f"{APP_NAME}: manutenção de impressoras jato de tinta")
    ap.add_argument("--tray", action="store_true", help="iniciar minimizado na bandeja")
    ap.add_argument("--selftest", action="store_true", help="monta a janela sem acessar a impressora e sai")
    ap.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    args = ap.parse_args(argv)

    if args.selftest:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QLockFile
    from PySide6.QtWidgets import QApplication

    from .core.config import CACHE_DIR, ensure_dirs
    from .ui.base import AppContext

    app = QApplication(sys.argv[:1])
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
    qt_tr = QTranslator(app)  # standard buttons (Yes, No, Save, Close...) in the user's language
    if qt_tr.load(QLocale.system(), "qtbase", "_", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(qt_tr)
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName(APP_RDNS)
    app.setQuitOnLastWindowClosed(False)
    ensure_dirs(migrate=not args.selftest)   # the self-test leaves the user's data alone

    if args.selftest:
        from .ui import dialogs
        from .ui.main_window import MainWindow
        ctx = AppContext()
        win = MainWindow(ctx, start_hidden=True, offline=True)
        for i in range(win.tabs.count()):
            win.tabs.setCurrentIndex(i)
            win.tabs.widget(i).grab()
        for cls in (dialogs.GuidedCleaningDialog, dialogs.AlignmentWizard, dialogs.WifiSetupDialog):
            cls(ctx, win).grab()
        dialogs.InstallReinkpyDialog(win).grab()
        print(f"{APP_NAME} {__version__}: selftest ok (Qt {__import__('PySide6').__version__})")
        return 0

    lock = QLockFile(str(CACHE_DIR / "instance.lock"))
    if not lock.tryLock(100):
        print(f"{APP_NAME} já está aberto.", file=sys.stderr)
        return 1

    from .ui.main_window import MainWindow
    win = MainWindow(AppContext(), start_hidden=args.tray)
    rc = app.exec()
    del win
    lock.unlock()
    return rc


if __name__ == "__main__":
    sys.exit(main())
