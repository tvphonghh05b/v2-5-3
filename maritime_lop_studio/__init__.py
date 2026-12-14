def __getattr__(name: str):
    if name == 'MaritimeLopStudioWidget':
        from maritime_lop_studio.ui.main_window import MainWindow
        return MainWindow
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
