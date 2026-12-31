def _md_cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _matchup_lines(matchup: dict) -> list[str]:
    lines = ["## Head-to-head", ""]
    subject_a = matchup.get("subject_a") or {}
    subject_b = matchup.get("subject_b") or {}
    winner = matchup.get("winner")
    winner_name = (subject_a if winner == "a" else subject_b if winner == "b" else {}).get("name")
    if winner_name:
        lines.append(f"**Winner: {winner_name}**")
        lines.append("")
    labels = []
    for subject in (subject_a, subject_b):
        for stat in subject.get("stats", []):
            if stat.get("label") and stat["label"] not in labels:
                labels.append(stat["label"])
    lines.append(f"| Stat | {_md_cell(subject_a.get('name', 'A'))} | {_md_cell(subject_b.get('name', 'B'))} |")
    lines.append("|------|------|------|")
    for label in labels:
        stat_a = next((x for x in subject_a.get("stats", []) if x.get("label") == label), {})
        stat_b = next((x for x in subject_b.get("stats", []) if x.get("label") == label), {})
        value_a = f"{_md_cell(stat_a.get('value', '—'))} ⚡" if stat_a.get("edge") else _md_cell(stat_a.get("value", "—"))
        value_b = f"{_md_cell(stat_b.get('value', '—'))} ⚡" if stat_b.get("edge") else _md_cell(stat_b.get("value", "—"))
        lines.append(f"| {_md_cell(label)} | {value_a} | {value_b} |")
    lines.append("")
    if subject_a.get("tagline") or subject_b.get("tagline"):
        lines.append(f"- {subject_a.get('name', 'A')}: {subject_a.get('tagline', '')}")
        lines.append(f"- {subject_b.get('name', 'B')}: {subject_b.get('tagline', '')}")
        lines.append("")
    lines.append(f"> **Verdict:** {matchup.get('verdict', '')}  ")
    lines.append(f"> {matchup.get('reasoning', '')}")
    lines.append("")
    evidence = matchup.get("evidence", [])
    if evidence:
        lines.append("**Evidence:**")
        for item in evidence:
            mark = "✓ verified" if item.get("verified") else "⚠ paraphrase (not found verbatim)"
            lines.append(f"- [S{item.get('source_id')}] \"{item.get('passage', '')}\" — {mark}")
        lines.append("")
    return lines


def report_to_markdown(report: dict) -> str:
    lines = []
    lines.append(f"# Research Report: {report.get('question', '')}")
    lines.append("")
    scope = report.get("scope")
    lines.append(f"**Scope:** {scope or 'unbounded'}")
    lines.append(
        f"**Generated:** {report.get('created_at', 'n/a')} | "
        f"**Mode:** {report.get('synthesis_source', 'n/a')} | "
        f"**Sources:** {len(report.get('sources', []))}"
    )
    lines.append("")

    lines.append("## Research question and scope")
    lines.append(f"- Question: {report.get('question', '')}")
    lines.append(f"- Scope: {scope or 'not specified'}")
    lines.append(f"- Planned queries: {', '.join(report.get('queries', []))}")
    lines.append("")

    lines.append("## Executive overview")
    lines.append(report.get("overview", "n/a"))
    lines.append("")

    matchup = report.get("matchup")
    if matchup:
        lines.extend(_matchup_lines(matchup))

    lines.append("## Key findings")
    findings = report.get("findings", [])
    if findings:
        for i, finding in enumerate(findings, 1):
            citations = ", ".join(f"[S{c['source_id']}]({c['url']})" for c in finding.get("citations", []))
            lines.append(f"{i}. **{finding['claim']}** ({finding.get('support', 'n/a')}) {citations}")
            for citation in finding.get("citations", []):
                lines.append(f"   > {citation['passage']}")
            lines.append("")
    else:
        lines.append("No findings could be extracted.")
        lines.append("")

    lines.append("## Areas of agreement")
    for item in report.get("agreements", []) or ["None identified."]:
        lines.append(f"- {item}")
    lines.append("")

    lines.append("## Areas of disagreement")
    for item in report.get("disagreements", []) or ["None identified (or conflict detection unavailable)."]:
        lines.append(f"- {item}")
    lines.append("")

    lines.append("## Important dates, definitions and context")
    for item in report.get("dates_and_context", []) or ["None extracted."]:
        lines.append(f"- {item}")
    lines.append("")

    lines.append("## Evidence gaps and open questions")
    for item in report.get("gaps", []) or ["None identified."]:
        lines.append(f"- {item}")
    lines.append("")

    lines.append("## Sources")
    lines.append("| # | Title | Publisher | Published | Retrieved | URL |")
    lines.append("|---|-------|-----------|-----------|-----------|-----|")
    for source in report.get("sources", []):
        lines.append(
            f"| S{source['id']} | {source['title']} | {source['publisher']} | "
            f"{source.get('published') or 'n/a'} | {source.get('retrieved_at', 'n/a')} | {source['url']} |"
        )
    lines.append("")

    validation = report.get("validation", {})
    lines.append("## Citation validation")
    lines.append(validation.get("summary", "Not validated."))
    lines.append("")

    lines.append("## Limitations")
    for item in report.get("limitations", []):
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)