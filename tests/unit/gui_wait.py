"""Wait for the Daily Activities dashboard, whose figures come from a thread (E03).

``TachoExplorer._show_daily_summary`` computes the totals (and, when needed,
the Reg. 561/2006 analysis) on a worker thread and draws them on the window's
thread when they are back. A test that opens the dashboard waits here before
it reads the table.
"""
import time


def wait_for_daily_summary(app, timeout=20.0):
    """Pump *app*'s event loop until no dashboard computation is pending."""
    end = time.monotonic() + timeout
    while app.__dict__.get("_daily_request") is not None:
        if time.monotonic() > end:
            raise AssertionError("the Daily Activities dashboard was not drawn")
        app.update()
        time.sleep(0.01)
    app.update()
    return app


def draw_daily_summary_now(app, activity_list, data, fast_refresh=True):
    """Compute and draw the dashboard on this thread (for window-less tests).

    The tests that build a ``TachoExplorer`` without Tk, with
    ``_update_dashboard_in_place`` mocked, check the figures: they get them
    from :func:`app.gui_daily_summary.build` and the same drawing step the
    window uses.
    """
    from app import gui_daily_summary
    summary = gui_daily_summary.build(
        activity_list, data, getattr(app, "_vu_slot_filter", "Slot 1"),
        show_infractions=False)
    app._draw_daily_summary(summary, activity_list, data, _fast_refresh=fast_refresh)
