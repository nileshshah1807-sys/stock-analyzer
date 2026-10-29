"""Program entry point: logging first, then the window."""
from __future__ import annotations

from stock_analyzer.logsetup import setup_logging


def main():
    setup_logging()
    # imported after logging is configured, so import-time warnings are logged too
    from stock_analyzer.ui.app import StockAnalyzerApp
    app = StockAnalyzerApp()
    app.mainloop()


if __name__ == "__main__":
    main()
