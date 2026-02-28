from __future__ import annotations

import re
import time
from collections import deque
from datetime import datetime
from typing import Any
from urllib.parse import quote, urljoin, urlparse

from bs4 import BeautifulSoup

from fetcher import CachedHttpClient
from models import MentionItem, PersonCandidate, ScheduleItem, SourceRecord
from utils import normalize_fio, normalize_spaces


EMAIL_RE = re.compile(r"[\w\.-]+@[\w\.-]+\.\w+")
PHONE_RE = re.compile(r"(\+?\d[\d\-\(\)\s]{7,}\d)")
ROOM_RE = re.compile(r"(каб(?:инет)?\.?\s*\d+[а-яa-z0-9\-]*)", re.IGNORECASE)
AUDIENCE_RE = re.compile(r"(?:аудитория|ауд\.)\s*[:\-]?\s*([0-9]{2,4}\s*[а-яa-z]{0,3})", re.IGNORECASE)


def _path_contains_keywords(url: str, keywords: list[str]) -> bool:
    if not keywords:
        return True
    path = urlparse(url).path.lower()
    return any(keyword in path for keyword in keywords)


def _path_contains_excluded(url: str, keywords: list[str]) -> bool:
    if not keywords:
        return False
    path = urlparse(url).path.lower()
    return any(keyword in path for keyword in keywords)


def _query_tokens(query_fio: str) -> tuple[str, str, str]:
    parts = [p for p in normalize_fio(query_fio).split(" ") if p]
    surname = parts[0] if parts else ""
    name = parts[1] if len(parts) > 1 else ""
    patronymic = parts[2] if len(parts) > 2 else ""
    return surname, name, patronymic


def _mention_anchor_index(page_text: str, query_fio: str) -> int:
    normalized_text = normalize_fio(page_text)
    query_norm = normalize_fio(query_fio)
    if query_norm:
        idx = normalized_text.find(query_norm)
        if idx != -1:
            return idx

    surname, name, patronymic = _query_tokens(query_fio)
    variants: list[str] = []
    if surname and name:
        variants.extend([f"{name} {surname}", f"{surname} {name}"])
    if surname and name and patronymic:
        variants.extend([f"{name} {surname}", f"{surname} {name[0]}. {patronymic[0]}.", f"{surname} {name[0]}.{patronymic[0]}."])
    if surname and name:
        variants.extend([f"{name[0]}. {surname}", f"{name[0]}.{surname}"])
    for variant in variants:
        idx = normalized_text.find(normalize_fio(variant))
        if idx != -1:
            return idx
    return -1


def _fio_mentioned(text: str, query_fio: str) -> bool:
    normalized_text = normalize_fio(text)
    normalized_query = normalize_fio(query_fio)
    if not normalized_query:
        return False
    if normalized_query in normalized_text:
        return True

    surname, name, patronymic = _query_tokens(query_fio)
    if not surname or surname not in normalized_text:
        return False
    if not name:
        return True
    if name in normalized_text:
        # For news pages, mentions often use only name + surname.
        if not patronymic or patronymic in normalized_text:
            return True
        reversed_pair = f"{name} {surname}"
        if reversed_pair in normalized_text:
            return True
    # Allow initials like "Е. Г." after surname.
    name_initial = name[0] if name else ""
    patronymic_initial = patronymic[0] if patronymic else ""
    patterns = []
    if name_initial and patronymic_initial:
        patterns.extend(
            [
                f"{surname} {name_initial} {patronymic_initial}",
                f"{surname} {name_initial}.{patronymic_initial}.",
                f"{surname} {name_initial}. {patronymic_initial}.",
                f"{name_initial}. {surname}",
                f"{name_initial}.{surname}",
            ]
        )
    elif name_initial:
        patterns.extend([f"{surname} {name_initial}", f"{surname} {name_initial}."])
    return any(pattern in normalized_text for pattern in patterns)


class BaseAdapter:
    def __init__(self, source_config: dict[str, Any], http_client: CachedHttpClient) -> None:
        self.cfg = source_config
        self.http = http_client
        self.start_urls = source_config.get("start_urls", [])
        configured_max = int(source_config.get("max_pages", 30))
        self.max_pages = max(configured_max, 10)
        self.crawl_time_limit_seconds = int(source_config.get("crawl_time_limit_seconds", 20))
        self.source_name = source_config.get("name", "unknown")

    def _same_host(self, base_url: str, target_url: str) -> bool:
        return urlparse(base_url).netloc == urlparse(target_url).netloc

    def crawl_pages(
        self,
        refresh: bool = False,
        include_keywords: list[str] | None = None,
        exclude_keywords: list[str] | None = None,
        seed_urls: list[str] | None = None,
    ) -> tuple[list[tuple[str, str]], list[SourceRecord]]:
        pages: list[tuple[str, str]] = []
        records: list[SourceRecord] = []
        visited: set[str] = set()
        merged_starts = list(dict.fromkeys((seed_urls or []) + self.start_urls))
        queue = deque(merged_starts)
        include_keywords = include_keywords or []
        exclude_keywords = exclude_keywords or []
        started = time.monotonic()

        while queue and len(visited) < self.max_pages:
            if time.monotonic() - started >= self.crawl_time_limit_seconds:
                break
            url = queue.popleft()
            if url in visited:
                continue
            visited.add(url)
            html, error, _ = self.http.fetch_text(url, refresh=refresh)
            fetched_at = datetime.now()
            records.append(
                SourceRecord(
                    source_name=self.source_name,
                    url=url,
                    fetched_at=fetched_at,
                    success=error is None and html is not None,
                    error=error,
                )
            )
            if not html:
                continue
            pages.append((url, html))

            soup = BeautifulSoup(html, "html.parser")
            for link in soup.find_all("a", href=True):
                candidate = urljoin(url, link["href"])
                if candidate in visited:
                    continue
                if not self._same_host(url, candidate):
                    continue
                if "#" in candidate:
                    candidate = candidate.split("#", 1)[0]
                if "mailto:" in candidate or "javascript:" in candidate:
                    continue
                if _path_contains_excluded(candidate, exclude_keywords):
                    continue
                if not _path_contains_keywords(candidate, include_keywords):
                    continue
                if candidate.startswith("http"):
                    queue.append(candidate)
        return pages, records


class StaffAdapter(BaseAdapter):
    def _normalize_room(self, value: str) -> str:
        normalized = normalize_spaces(value)
        if not normalized:
            return ""
        lowered = normalized.lower()
        if "," in normalized and ("барнаул" in lowered or "россий" in lowered or "край" in lowered):
            return ""
        if "пр." in lowered and "ленина" in lowered:
            return ""
        return normalized

    def _extract_from_staff_list_page(self, url: str, soup: BeautifulSoup, query_fio: str) -> PersonCandidate | None:
        department = ""
        dep_tag = soup.find(["h2", "h1"], string=lambda s: bool(s and "кафед" in s.lower()))
        if dep_tag:
            department = normalize_spaces(dep_tag.get_text(" ", strip=True))
        if not department:
            full_text = normalize_spaces(soup.get_text(" ", strip=True))
            dep_match = re.search(r"(Кафедра\s+«[^»]+»)", full_text, flags=re.IGNORECASE)
            if dep_match:
                department = normalize_spaces(dep_match.group(1))

        for link in soup.find_all("a", href=True):
            link_text = normalize_spaces(link.get_text(" ", strip=True))
            if not _fio_mentioned(link_text, query_fio):
                continue
            href = urljoin(url, link["href"])
            if "/staff/" not in href:
                continue
            block = link.find_parent("div", class_="vcard") or link.find_parent(["li", "p"]) or link.parent or link
            block_text = normalize_spaces(block.get_text(" ", strip=True))
            coord = block.select_one("span.coord") if hasattr(block, "select_one") else None
            coord_text = normalize_spaces(coord.get_text(" ", strip=True)) if coord else block_text
            email_match = EMAIL_RE.search(coord_text)
            phone_match = PHONE_RE.search(coord_text)
            audience_match = AUDIENCE_RE.search(coord_text)
            room = self._normalize_room(normalize_spaces(audience_match.group(1)) if audience_match else "")
            position = ""
            if hasattr(block, "select_one"):
                post_tag = block.select_one("span.post, span.role, [itemprop='Post'], [itemprop='post']")
                if post_tag:
                    position = normalize_spaces(post_tag.get_text(" ", strip=True))
            if not position:
                position = normalize_spaces(block_text.replace(link_text, "").split("кандидат")[0]).strip() or ""

            # Keep contact fields empty if they are not present in this person block.
            return PersonCandidate(
                fio=link_text,
                department=department,
                position=position,
                email=email_match.group(0) if email_match else "",
                phone=normalize_spaces(phone_match.group(1)) if phone_match else "",
                room=room,
                source_url=href,
            )
        return None

    def _extract_candidates_from_sveden(self, url: str, soup: BeautifulSoup, query_fio: str) -> list[PersonCandidate]:
        candidates: list[PersonCandidate] = []
        rows = soup.select("tr[itemprop='structOrgUprav']")
        for row in rows:
            fio_cell = row.find(attrs={"itemprop": "fio"})
            if not fio_cell:
                continue
            fio = normalize_spaces(fio_cell.get_text(" ", strip=True))
            if not _fio_mentioned(fio, query_fio):
                continue
            dep_cell = row.find(attrs={"itemprop": "name"})
            post_cell = row.find(attrs={"itemprop": "post"})
            room_cell = row.find(attrs={"itemprop": "addressStr"})
            email_cell = row.find(attrs={"itemprop": "email"})
            site_cell = row.find(attrs={"itemprop": "site"})
            site_url = url
            if site_cell and site_cell.find("a", href=True):
                site_url = urljoin(url, site_cell.find("a", href=True)["href"])
            candidates.append(
                PersonCandidate(
                    fio=fio,
                    department=normalize_spaces(dep_cell.get_text(" ", strip=True)) if dep_cell else "",
                    position=normalize_spaces(post_cell.get_text(" ", strip=True)) if post_cell else "",
                    email=normalize_spaces(email_cell.get_text(" ", strip=True)) if email_cell else "",
                    phone="",
                    room=self._normalize_room(normalize_spaces(room_cell.get_text(" ", strip=True))) if room_cell else "",
                    source_url=site_url,
                )
            )
        return candidates

    def _extract_from_profile_block(self, url: str, soup: BeautifulSoup, query_fio: str) -> PersonCandidate | None:
        page_text = normalize_spaces(soup.get_text(" ", strip=True))
        if not _fio_mentioned(page_text, query_fio):
            return None

        fio = query_fio
        h2 = soup.find(["h2", "h1"])
        department = normalize_spaces(h2.get_text(" ", strip=True)) if h2 else ""
        if "кафед" not in department.lower():
            department = ""

        position = ""
        role_tag = soup.select_one("[itemprop='jobTitle'], [itemprop='post']")
        if role_tag:
            position = normalize_spaces(role_tag.get_text(" ", strip=True))

        coord = soup.select_one("span.coord")
        coord_text = normalize_spaces(coord.get_text(" ", strip=True)) if coord else ""

        email_match = EMAIL_RE.search(coord_text)
        phone_match = PHONE_RE.search(coord_text)
        audience_match = AUDIENCE_RE.search(coord_text)

        room = ""
        if audience_match:
            room = self._normalize_room(normalize_spaces(audience_match.group(1)))
        else:
            room_match = ROOM_RE.search(coord_text)
            if room_match:
                room = self._normalize_room(normalize_spaces(room_match.group(1)))

        fio_tag = soup.find(string=lambda s: bool(s and _fio_mentioned(s, query_fio)))
        if fio_tag:
            fio = normalize_spaces(str(fio_tag))

        if not position:
            strong_or_span = soup.find(["strong", "span"], string=lambda s: bool(s and "доцент" in s.lower()))
            if strong_or_span:
                position = normalize_spaces(strong_or_span.get_text(" ", strip=True))
        if "заведующ" in position.lower():
            position = position.upper()

        return PersonCandidate(
            fio=fio,
            department=department,
            position=position,
            email=email_match.group(0) if email_match else "",
            phone=normalize_spaces(phone_match.group(1)) if phone_match else "",
            room=room,
            source_url=url,
        )

    def search(self, query_fio: str, refresh: bool = False) -> tuple[list[PersonCandidate], list[SourceRecord]]:
        candidates: list[PersonCandidate] = []
        records: list[SourceRecord] = []
        target_urls = [
            "https://www.altstu.ru/sveden/struct/",
            "https://www.altstu.ru/sveden/employees/",
            "https://www.altstu.ru/structure/chair/pm/",
            "https://www.altstu.ru/structure/chair/pm/staff/",
        ]

        for url in target_urls:
            html, error, _ = self.http.fetch_text(url, refresh=refresh)
            records.append(
                SourceRecord(
                    source_name=self.source_name,
                    url=url,
                    fetched_at=datetime.now(),
                    success=error is None and html is not None,
                    error=error,
                )
            )
            if not html:
                continue
            soup = BeautifulSoup(html, "html.parser")
            if "/sveden/" in url:
                candidates.extend(self._extract_candidates_from_sveden(url, soup, query_fio))
            if "/staff/" in url and "/chair/" in url:
                list_candidate = self._extract_from_staff_list_page(url, soup, query_fio)
                if list_candidate:
                    candidates.append(list_candidate)
            elif "/sveden/" not in url:
                profile_candidate = self._extract_from_profile_block(url, soup, query_fio)
                if profile_candidate:
                    candidates.append(profile_candidate)

        # Follow department page from structured rows to enrich with phone/audience.
        for candidate in list(candidates):
            if not candidate.source_url or "/structure/" not in candidate.source_url:
                continue
            if "/staff/" in candidate.source_url:
                continue
            html, error, _ = self.http.fetch_text(candidate.source_url, refresh=refresh)
            records.append(
                SourceRecord(
                    source_name=self.source_name,
                    url=candidate.source_url,
                    fetched_at=datetime.now(),
                    success=error is None and html is not None,
                    error=error,
                )
            )
            if not html:
                continue
            profile_soup = BeautifulSoup(html, "html.parser")
            enriched = self._extract_from_profile_block(candidate.source_url, profile_soup, query_fio)
            if not enriched:
                continue
            if enriched.phone:
                candidate.phone = enriched.phone
            if enriched.room:
                candidate.room = enriched.room
            if enriched.position:
                candidate.position = enriched.position
            if enriched.department:
                candidate.department = enriched.department
            if enriched.email:
                candidate.email = enriched.email

            staff_url = candidate.source_url.rstrip("/") + "/staff/"
            staff_html, staff_error, _ = self.http.fetch_text(staff_url, refresh=refresh)
            records.append(
                SourceRecord(
                    source_name=self.source_name,
                    url=staff_url,
                    fetched_at=datetime.now(),
                    success=staff_error is None and staff_html is not None,
                    error=staff_error,
                )
            )
            if staff_html:
                staff_soup = BeautifulSoup(staff_html, "html.parser")
                from_list = self._extract_from_staff_list_page(staff_url, staff_soup, query_fio)
                if from_list:
                    if from_list.department:
                        candidate.department = from_list.department
                    if from_list.position:
                        candidate.position = from_list.position
                    candidate.email = from_list.email
                    candidate.phone = from_list.phone
                    candidate.room = from_list.room
                    candidate.source_url = from_list.source_url

        # Prefer detailed profile candidates with phone/audience over generic rows.
        dedup: dict[str, PersonCandidate] = {}
        for candidate in candidates:
            key = normalize_fio(candidate.fio) or normalize_fio(query_fio)
            prev = dedup.get(key)
            if not prev:
                dedup[key] = candidate
                continue
            prev_score = (
                int(bool(prev.department)) * 2
                + int(bool(prev.position))
                + int(bool(prev.phone))
                + int(bool(prev.room))
                + int(bool(prev.email))
            )
            cur_score = (
                int(bool(candidate.department)) * 2
                + int(bool(candidate.position))
                + int(bool(candidate.phone))
                + int(bool(candidate.room))
                + int(bool(candidate.email))
            )
            if cur_score > prev_score:
                dedup[key] = candidate
        candidates = list(dedup.values())
        return candidates, records


class ScheduleAdapter(BaseAdapter):
    def search(self, query_fio: str, refresh: bool = False) -> tuple[list[ScheduleItem], list[SourceRecord]]:
        pages: list[tuple[str, str]] = []
        records: list[SourceRecord] = []
        items: list[ScheduleItem] = []
        surname, _, _ = _query_tokens(query_fio)
        if not surname:
            return items, records

        list_url = f"https://www.altstu.ru/main/schedule/teacher/?l={quote(surname[0].upper())}"
        html, error, _ = self.http.fetch_text(list_url, refresh=refresh)
        records.append(
            SourceRecord(
                source_name=self.source_name,
                url=list_url,
                fetched_at=datetime.now(),
                success=error is None and html is not None,
                error=error,
            )
        )
        if not html:
            return items, records
        pages.append((list_url, html))

        list_soup = BeautifulSoup(html, "html.parser")
        teacher_links: list[tuple[str, str]] = []
        for link in list_soup.find_all("a", href=True):
            link_text = normalize_spaces(link.get_text(" ", strip=True))
            if not _fio_mentioned(link_text, query_fio):
                continue
            href = urljoin(list_url, link["href"])
            if "/main/schedule/teacher/" not in href:
                continue
            teacher_links.append((href, link_text))

        for teacher_url, _ in teacher_links[:3]:
            teacher_html, teacher_error, _ = self.http.fetch_text(teacher_url, refresh=refresh)
            records.append(
                SourceRecord(
                    source_name=self.source_name,
                    url=teacher_url,
                    fetched_at=datetime.now(),
                    success=teacher_error is None and teacher_html is not None,
                    error=teacher_error,
                )
            )
            if not teacher_html:
                continue
            pages.append((teacher_url, teacher_html))

        for url, html in pages:
            if "/main/schedule/teacher/" not in url or url.rstrip("/").endswith("/teacher"):
                continue
            soup = BeautifulSoup(html, "html.parser")
            current_date = ""
            for row in soup.find_all("tr"):
                day_header = row.find("th", class_="day") or row.find("th")
                if day_header:
                    day_text = normalize_spaces(day_header.get_text(" ", strip=True))
                    if re.search(r"\d{2}\.\d{2}\.\d{4}", day_text):
                        current_date = day_text
                        continue
                cells = row.find_all("td")
                if not cells:
                    continue
                cell_text = [normalize_spaces(c.get_text(" ", strip=True)) for c in cells]
                first_cell = cell_text[0] if cell_text else ""
                if re.search(r"\d{2}\.\d{2}\.\d{4}", first_cell) and not re.search(r"\d{2}:\d{2}", first_cell):
                    current_date = first_cell
                    continue
                if len(cell_text) < 4:
                    continue
                time_value = cell_text[0]
                if not re.search(r"\d{2}:\d{2}\s*[-–]\s*\d{2}:\d{2}", time_value):
                    continue
                group_name = cell_text[1]
                discipline = cell_text[2]
                room = cell_text[3]
                fmt = "online" if "онлайн" in discipline.lower() else ""
                items.append(
                    ScheduleItem(
                        date=current_date,
                        time=time_value,
                        discipline=discipline,
                        group_name=group_name,
                        room=room,
                        format=fmt,
                        source_url=url,
                    )
                )
        return items, records


class NewsAdapter(BaseAdapter):
    def _collect_article_links(self, page_url: str, html: str) -> list[str]:
        soup = BeautifulSoup(html, "html.parser")
        article_urls: list[str] = []
        for link in soup.find_all("a", href=True):
            href = urljoin(page_url, link["href"])
            if "/news/" not in href:
                continue
            if "#" in href:
                href = href.split("#", 1)[0]
            if href.rstrip("/").endswith("/main/news"):
                continue
            article_urls.append(href)
        return list(dict.fromkeys(article_urls))

    def _fetch_and_filter_mentions(
        self,
        article_urls: list[str],
        query_fio: str,
        refresh: bool,
        records: list[SourceRecord],
        mentions: list[MentionItem],
        max_mentions: int,
    ) -> None:
        query_norm = normalize_fio(query_fio)
        for article_url in article_urls:
            if len(mentions) >= max_mentions:
                break
            article_html, article_error, _ = self.http.fetch_text(article_url, refresh=refresh)
            records.append(
                SourceRecord(
                    source_name=self.source_name,
                    url=article_url,
                    fetched_at=datetime.now(),
                    success=article_error is None and article_html is not None,
                    error=article_error,
                )
            )
            if article_error or not article_html:
                continue
            page_soup = BeautifulSoup(article_html, "html.parser")
            page_text = normalize_spaces(page_soup.get_text(" ", strip=True))
            if not _fio_mentioned(page_text, query_fio):
                continue

            title = ""
            title_tag = page_soup.find(["h1", "title", "h2"])
            if title_tag:
                title = normalize_spaces(title_tag.get_text(" ", strip=True))
            if not title:
                title = "Упоминание преподавателя"

            date = ""
            date_match = re.search(r"\b\d{1,2}[./]\d{1,2}[./]\d{2,4}\b", page_text)
            if date_match:
                date = date_match.group(0)

            idx = _mention_anchor_index(page_text, query_fio)
            snippet = ""
            if idx != -1:
                left = max(0, idx - 130)
                right = min(len(page_text), idx + 130)
                snippet = normalize_spaces(page_text[left:right])
            if not snippet:
                snippet = normalize_spaces(page_text[:220])

            mentions.append(
                MentionItem(
                    title=title,
                    date=date,
                    url=article_url,
                    snippet=snippet,
                )
            )

    def search(self, query_fio: str, refresh: bool = False) -> tuple[list[MentionItem], list[SourceRecord]]:
        records: list[SourceRecord] = []
        mentions: list[MentionItem] = []
        max_mentions = int(self.cfg.get("max_mentions", 5))

        surname, _, _ = _query_tokens(query_fio)
        search_url = f"https://www.altstu.ru/search/?kw={quote(surname)}" if surname else ""
        if search_url:
            search_html, search_error, _ = self.http.fetch_text(search_url, refresh=refresh)
            records.append(
                SourceRecord(
                    source_name=self.source_name,
                    url=search_url,
                    fetched_at=datetime.now(),
                    success=search_error is None and search_html is not None,
                    error=search_error,
                )
            )
            if search_html:
                search_links = self._collect_article_links(search_url, search_html)
                self._fetch_and_filter_mentions(
                    article_urls=search_links[:12],
                    query_fio=query_fio,
                    refresh=refresh,
                    records=records,
                    mentions=mentions,
                    max_mentions=max_mentions,
                )
                if len(mentions) >= 2:
                    return mentions, records

        news_url = "https://www.altstu.ru/main/news/"
        html, error, _ = self.http.fetch_text(news_url, refresh=refresh)
        records.append(
            SourceRecord(
                source_name=self.source_name,
                url=news_url,
                fetched_at=datetime.now(),
                success=error is None and html is not None,
                error=error,
            )
        )
        if not html:
            return mentions, records
        article_urls = self._collect_article_links(news_url, html)
        self._fetch_and_filter_mentions(
            article_urls=article_urls[:20],
            query_fio=query_fio,
            refresh=refresh,
            records=records,
            mentions=mentions,
            max_mentions=max_mentions,
        )
        return mentions, records
