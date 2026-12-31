"""Working time under Directive 2002/15/EC in the window: data and texts, no Tk.

The window shows the analysis the CLI (``--rules``) runs,
:func:`core.analysis.working_time.analyse_result`, never a check of its own.
This module builds its tables and sentences from the structured results, so
that they can be translated; the reasons are word for word those of the
analysis. It is a section of its own: nothing here enters the Reg. 561/2006
results, their counts or the file's verdict.
"""
import logging
from datetime import datetime

from app.gui_data import _fmt_duration_minutes
from app.gui_text import Columns
from app.i18n import _
from core.analysis import working_time as wt

_log = logging.getLogger(__name__)


def analyse(data):
    """The report for a parsed driver card, or ``None`` when there is nothing to show."""
    try:
        report = wt.analyse_result(data)
    except Exception:
        _log.exception("Working time analysis failed")
        return None
    return report if report["status"] == "analysed" else None


def section_title():
    return _("Working time (Dir. 2002/15/EC)")


def section_short_title():
    """The title over the table when the whole one does not fit."""
    return _("Working time")


def weeks_title():
    return _("Weekly working time")


def section_note(report=None):
    """The sentence under the title of both views; with *report*, its counts below."""
    note = _("Directive 2002/15/EC (Italy: D.Lgs. 234/2007), apart from the Regulation (EC) "
             "No 561/2006 results. Times in UTC.")
    return note if report is None else f"{note}\n{summary_line(report)}"


def status_text(status):
    return _("Infringement") if status == wt.STATUS_INFRINGEMENT else _("To be checked")


def rule_name(rule):
    return {
        wt.RULE_CONSECUTIVE: _("Work without a break (at most 6 hours)"),
        wt.RULE_BREAKS: _("Break total in the working day"),
        wt.RULE_NIGHT: _("10 hours in 24 hours with night work"),
        wt.RULE_WEEK: _("60 hours of work in a week"),
        wt.RULE_AVERAGE: _("Average of 48 hours a week over 4 months"),
    }[rule]


def _article(rule):
    return {
        wt.RULE_CONSECUTIVE: _("Dir. 2002/15 art. 5(1)"),
        wt.RULE_BREAKS: _("Dir. 2002/15 art. 5(1)-(2)"),
        wt.RULE_NIGHT: _("Dir. 2002/15 art. 7(1)"),
        wt.RULE_WEEK: _("Dir. 2002/15 art. 4"),
        wt.RULE_AVERAGE: _("Dir. 2002/15 art. 4"),
    }[rule]


def explanation(finding):
    """What the card shows, then why the result is not certain."""
    rule, measured = finding["rule"], _fmt_duration_minutes(finding["measured"])
    if rule == wt.RULE_CONSECUTIVE:
        if finding["status"] == wt.STATUS_INFRINGEMENT:
            first = _("{time} of work with no break of at least 15 minutes.").format(time=measured)
        else:
            first = _("{time} of work with no recorded break.").format(time=measured)
    elif rule == wt.RULE_BREAKS:
        first = _("{work} of work in the working day with {taken} of break ({needed} needed).").format(
            work=_fmt_duration_minutes(finding["work_min"]), taken=measured,
            needed=_fmt_duration_minutes(finding["limit"]))
    elif rule == wt.RULE_NIGHT:
        first = _("{time} of work within 24 hours that include work between 01:00 and 04:00 UTC, which may be "
                  "night work (the national night is set by the local clock).").format(time=measured)
    elif rule == wt.RULE_WEEK:
        first = _("{time} of work in the week (absolute limit 60 hours, allowed only if the 4-month "
                  "average stays within 48 hours).").format(time=measured)
    elif finding.get("over_weeks_with_data"):
        first = _("Average of {time} of work a week over the weeks with data of these 4 months "
                  "({missing} without): the 48-hour limit cannot be judged.").format(
                      time=measured, missing=finding["weeks_without_data"])
    else:
        first = _("Average of {time} of work a week over the 4 months (limit 48 hours).").format(
            time=measured)
    return " ".join([first, *(reason_text(code) for code in finding["reasons"])])


def reason_text(code):
    return {
        "availability": _("Time marked as availability is not counted as a break, but a break may "
                          "have been marked that way."),
        "unrecorded": _("Unrecorded time may hide a break or rest."),
        "data_edge": _("The data start or end inside this working day."),
        "night_derogation": _("General rule: collective agreements or national law may derogate "
                              "(art. 8(1)), and the program does not know which apply."),
        "week_derogation": _("A collective agreement may set other limits."),
        "missing_weeks": _("Some weeks of the period have no data."),
        "out_of_scope": _("This result depends on driving recorded as out of scope (OUT) being counted as "
                          "work; the card does not say whether that time was work or rest."),
    }[code]


def night_title(report):
    return _("Over 10 h across 2 days ({count})").format(
        count=len(report["night_across_days"]))


def night_note(report):
    """The one note on the periods over 10 h only across two working days."""
    return _("Periods over 10 hours of work in 24 with work between 01:00 and 04:00 UTC (possibly night work) "
             "only when two working days are counted together: {count}. The Directive limits daily "
             "working time in each 24-hour period, so this reading is uncertain: they are not among "
             "the results.").format(
                 count=len(report["night_across_days"]))


def night_table(report):
    columns = Columns([_("From"), _("To"), _("Measured")])
    columns.copy_note = copy_note()
    rows = [[_when(item["start"]), _when(item["end"]), _fmt_duration_minutes(item["measured"])]
            for item in report["night_across_days"]]
    return columns, rows


def about(report):
    """The paragraphs that hold for every result of *report*."""
    totals = report["totals"]
    lines = []
    if report["night_across_days"]:
        lines.append(f"{night_note(report)} {_('The periods are listed under this section in the tree.')}")
    lines += [
        _("Working time is driving and other work as marked on the card. Under the Directive, "
          "availability is not working time unless national law or a collective agreement says "
          "otherwise; the program does not count it."),
        _("Work for other employers is not on the card, and the card does not say whether the "
          "holder is self-employed."),
        _("Collective agreements or national law may derogate from the weekly and night limits, "
          "not from the breaks."),
        _("The 4-month period is the program's reading: the texts fix it for the 60-hour case; a "
          "collective agreement may use up to 6 months."),
        _("The night is set by the local clock; the times here are in UTC and differ from local time by up to 3 hours."),
    ]
    if totals["available_min"]:
        lines.append(_("Availability in the period, not counted: {time}.").format(
            time=_fmt_duration_minutes(totals["available_min"])))
    if totals["unrecorded_in_working_days_min"]:
        lines.append(_("Unrecorded time inside working days: {time}. Breaks or rest may be "
                       "missing.").format(
                           time=_fmt_duration_minutes(totals["unrecorded_in_working_days_min"])))
    if totals.get("out_of_scope_min"):
        lines.append(_("Driving recorded as out of scope (OUT): {time}. It is counted as work only in the "
                       "unfavourable reading; results that depend on it are To be checked.").format(
                           time=_fmt_duration_minutes(totals["out_of_scope_min"])))
    if totals["possible_night_work_days"]:
        lines.append(_("Working days with work between 21:00 and 07:00 UTC but not between 01:00 and "
                       "04:00, possibly night work, not judged: {count}.").format(
                           count=totals["possible_night_work_days"]))
    return lines


def summary_line(report):
    summary = report["summary"]
    return _("Infringements: {infringements} · To be checked: {indeterminate}").format(
        infringements=summary["infringements"], indeterminate=summary["indeterminate"])


def nothing_found():
    return _("Nothing found in what the card records. This does not show that the limits "
             "were respected.")


def _when(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%MZ").strftime("%d/%m/%Y %H:%M UTC")


def result_table(report):
    """``(columns, rows)``: one row per result, in the order of ``report["findings"]``."""
    columns = Columns([_("Result"), _("From"), _("Rule"), _("Measured"), _("To"), _("Explanation")])
    #: Added to the rows copied to the clipboard, as the 561 note is.
    columns.copy_note = copy_note()
    rows = [[status_text(f["status"]), _when(f["start"]),
             f"{_article(f['rule'])} · {rule_name(f['rule'])}",
             _fmt_duration_minutes(f["measured"]), _when(f["end"]), explanation(f)]
            for f in report["findings"]]
    return columns, rows


def week_table(report):
    columns = Columns([_("Week from"), _("Driving"), _("Other work"), _("Working time"),
                       _("Availability"), _("Unrecorded"), _("Weekly average, 4 months")])
    columns.copy_note = copy_note()
    rows = []
    for week in report["weeks"]:
        average = week["average_4_months_min"]
        year, month, day = week["start"].split("-")
        rows.append([f"{day}/{month}/{year}",
                     *(_fmt_duration_minutes(week[key]) for key in (
                         "drive_min", "work_min", "working_min", "available_min", "unrecorded_min")),
                     _fmt_duration_minutes(average) if average is not None else "—"])
    return columns, rows


def copy_note():
    return f"{section_title()}: {_('Indicative only; not a legal determination.')}"
