"""Decode structured data and forms from InfoJobs' server-rendered pages."""

import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from transport import Failure


def soup(html):
    return BeautifulSoup(html, "html.parser")


def label(node):
    return node.get_text(" ", strip=True) if node is not None else None


def form(html, action):
    for candidate in soup(html).find_all("form"):
        if candidate.get("method", "").lower() == "post" and urlsplit(candidate.get("action", "")).path == action:
            return candidate
    raise Failure("expected_form_missing", 3)


def field_value(element):
    return element.get("value", "") if element.name == "input" else element.get_text()


def cv_form(form_node):
    fields = {node["name"]: field_value(node) for node in form_node.select("input[name],textarea[name]")}
    if set(fields) != {"textCvData", "codeCV", "xsrfa"} or not fields["xsrfa"]:
        raise Failure("cv_form_changed")
    return fields


def personal_form(form_node):
    province = form_node.select_one('select[name="provincias"] option[selected]')
    town = form_node.select_one('input[name="poblacion"]')
    if (
        form_node.get("enctype") != "multipart/form-data" or not province
        or not town or not province.get("value") or not town.get("value")
    ):
        raise Failure("unsupported_profile_address_form")
    fields = {}
    for node in form_node.select("input[name],select[name],textarea[name]"):
        name = node["name"]
        if node.has_attr("disabled") or name in {"provincias", "poblacion"}:
            continue
        if node.get("type") in {"radio", "checkbox"} and not node.has_attr("checked"):
            continue
        if node.name == "select":
            option = node.select_one("option[selected]") or node.select_one("option")
            fields[name] = option.get("value", option.get_text()) if option else ""
        else:
            fields[name] = field_value(node)
    if not fields.get("xsrfa") or not fields.get("codeCV") or fields.get("photoFile", "") != "0":
        raise Failure("profile_form_changed")
    fields["provinciasHidden"] = province["value"]
    fields["poblacionHidden"] = town["value"]
    return fields


def consent_gate(form_node):
    """(offer code, forced) when the submit stays a button until the offer's GDPR consent is accepted."""
    button = form_node.select_one("#botonEnviar")
    match = re.search(r"hasConsentAcceptedForOffer\('(\w+)',\s*(true|false)\)", button.get("onclick", "") if button else "")
    return (match[1], match[2] == "true") if match else None


def screening(form_node):
    questions = []
    for group in form_node.select("fieldset"):
        controls = group.select('input[name^="preg_"],textarea[name^="pregunta_abierta_"]')
        if not controls:
            continue
        prompt = label(group.select_one("legend"))
        if controls[0].name == "textarea":
            questions.append({"field": controls[0]["name"], "prompt": prompt, "type": "text"})
            continue
        options = [
            {"value": item["value"], "label": label(group.find("label", attrs={"for": item.get("id")}))}
            for item in controls
        ]
        questions.append({
            "field": controls[0]["name"], "prompt": prompt, "type": "choice", "options": options,
            # Killer questions can offer only "Sí, ..." answers: no truthful choice without the skill.
            "only_yes_options": all(re.match(r"\s*s[ií]\b", option["label"] or "", re.I) for option in options),
        })
    return questions


def text(node):
    return " ".join(node.get_text(" ", strip=True).split()) if node is not None else None


def applications(html):
    """Own applications of a list.xhtml page; the recommendation blocks between them are skipped."""
    page = soup(html)
    container = page.select_one("#applications-container")
    if container is None:
        raise Failure("applications_page_changed")
    items = []
    for row in container.select('li[id^="inscription-"]'):
        link = row.select_one('a[id^="link-nombre-oferta-"]')
        ident = re.search(r"id_public=([\w-]+)", link.get("href", "")) if link else None
        if ident is None:
            raise Failure("applications_page_changed")
        badges = [text(node) for node in row.select(":scope > div.item > ul.list-inline li span")]
        items.append({
            "id": ident[1], "title": text(link), "company": text(row.select_one('a[id^="link-nombre-empresa-"]')),
            "updated": badges[0] if badges else None, "statuses": badges[1:],
        })
    following = page.select_one("#pageNext")
    next_page = re.search(r"pag=(\d+)", following.get("onclick", "")) if following else None
    if not items and container.select_one("#application-list"):
        raise Failure("applications_page_changed")
    return {
        "items": items, "next_page": int(next_page[1]) if next_page else None,
        "truncated": bool(next_page), "next_cursor": next_page[1] if next_page else None,
        # An empty list renders a message instead of #application-list; a changed page fails above.
        "empty_message": None if items else text(container),
    }


def alerts(html):
    """Saved alerts of saved-searches/list.xhtml: id, name, creation date and the search link they rerun."""
    container = soup(html).select_one("#ul-alertas")
    if container is None:
        raise Failure("alerts_page_changed")
    items = []
    for row in container.select(":scope > li[id^=alerta-]"):
        link = row.select_one("a[id^=nombre-alerta-]")
        if link is None:
            raise Failure("alerts_page_changed")
        items.append({"id": row["id"].removeprefix("alerta-"), "name": text(link),
                      "created": text(row.select_one("span.alternative:not(.dt)")), "search_url": link.get("href")})
    return {"items": items, "count": len(items), "truncated": False, "next_cursor": None}


def application_detail(html):
    """Timeline and the sent CV, cover letter and screening answers of list-events.xhtml."""
    page = soup(html)
    title = page.select_one(".job-list-title a")
    if title is None:
        raise Failure("application_page_changed")
    details = None
    for heading in page.find_all("h3"):
        if text(heading) == "Detalles de tu inscripción":
            details = heading.find_next_sibling("ul")
    letter = None
    if details is not None and not any(text(node).startswith("Sin carta") for node in details.find_all("p")):
        wrapper = next((node for node in details.select('div[id^="contentWrapper-"]') if node["id"] != "contentWrapper-killerQuestions"), None)
        items = details.find_all("li", recursive=False)
        # shortcut: no capture with a sent letter exists; fall back to the second detail row's text.
        letter = text(wrapper) if wrapper is not None else text(items[1]) if len(items) > 1 else None
    cv = details.select_one("dd a") if details is not None else None
    return {
        "title": text(title), "offer_url": title.get("href"),
        "company": text(page.select_one(".job-list-subtitle a")),
        "badges": [text(node) for node in page.select(".job-list .item ul li span")],
        "notice": text(page.select_one(".alternative-action")),
        "events": [{"text": text(event.select_one("p")), "time": text(event.select_one("time"))}
                   for event in page.select("li.timeline-event")],
        "cv": text(cv),
        "cover_letter": letter,
        "answers": [{"question": text(item.find("dt")), "answer": text(item.find("dd"))}
                    for item in page.select("#contentWrapper-killerQuestions dl")],
    }


def apply_fields(form_node, answers, letter, attachment_id, cv_code=None):
    questions = screening(form_node)
    expected = {question["field"] for question in questions}
    if not isinstance(answers, dict) or answers.keys() != expected:
        raise Failure("screening_fields_do_not_match", 2, data=questions)
    for question in questions:
        value = answers[question["field"]]
        if not isinstance(value, str) or not value.strip():
            raise Failure("empty_or_invalid_screening_answer", 2)
        if "options" in question and value not in {option["value"] for option in question["options"]}:
            raise Failure("unknown_screening_option", 2)

    # The form shows this list only when the account has several CVs.
    offered = [option.get("value") for option in form_node.select('select[name="sCodigoCv"] option')]
    if cv_code and cv_code not in offered:
        raise Failure("cv_code_not_in_application_form", 2, data={"offered": offered})

    letter_mode = "carta_crear" if letter is not None else "nocarta"
    hidden_selected_letter = form_node.select_one('input[id^="text-"]')
    fields = []
    for node in form_node.select('input[name],select[name="sCodigoCv"],textarea[name]'):
        name = node["name"]
        kind = node.get("type")
        if kind == "checkbox" or node.has_attr("disabled"):
            continue
        if name in answers:
            if kind == "radio" and node.get("value") != answers[name]:
                continue
            value = answers[name]
        elif name == "opcionCarta":
            if node.get("value") != letter_mode:
                continue
            value = letter_mode
        elif kind == "radio" and not node.has_attr("checked"):
            continue
        elif name == "personalCvId":
            value = attachment_id or ""
        elif name == "personalCvCount":
            value = "1" if attachment_id else "0"
        elif node.name == "select":
            option = node.select_one("option[selected]") or node.select_one("option")
            if option is None:
                continue
            value = cv_code or option.get("value")
            if not value:
                raise Failure("application_form_changed")
        elif name == "textoCartaCrear":
            value = letter or ""
        elif name == "textoCartaElegir":
            value = field_value(hidden_selected_letter) if hidden_selected_letter else ""
        else:
            value = field_value(node)
        fields.append([name, value])
    required = expected | {"id_oferta", "personalCvId", "personalCvCount", "opcionCarta", "xsrfa"}
    mapped = dict(fields)
    if not required <= mapped.keys() or not mapped["xsrfa"]:
        raise Failure("application_form_changed")
    return fields
