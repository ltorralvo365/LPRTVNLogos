#!/usr/bin/env python3
"""Build one gzipped XMLTV guide for non-Vodafone adult channels and TV2000."""

import argparse
import copy
import gzip
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[2]
VODAFONE_HOST = "rr.cdn.vodafone.pt"
PENTHOUSE_ID = "Penthouse.pt"
TV2000_ID = "TV2000"
FEED_URL = "https://epgshare01.online/epgshare01/epg_ripper_{}.xml.gz"

# The feed IDs are masked to the exact tvg-id values used in the playlists.
SOURCE_IDS_BY_FEED = {
    "PL1": {
        "Blue.Hustler.pl": "BlueHustler.pt",
        "Hustler.TV.pl": "HustlerTV.pt",
        "Brazzers.TV.Europe.pl": "BrazzersTV.pt",
        "Erox.HD.pl": "EroX.pt",
        "Eroxxx.HD.pl": "EroXXX.pt",
        "Vivid.RED.HD.pl": "VividRed.pt",
        "Vivid.Touch.pl": "VividTouch.pt",
        "Private.TV.HD.pl": "PrivateTV.pt",
    },
    "BE2": {"VividTV.be": "VividTV.pt"},
    "NL1": {"Playboy.TV.Europe.nl": "PlayboyTVEurope"},
    "UA1": {"Penthouse.Passion.[EU].ua": "Penthouse.pt"},
    "CH1": {"TV2000.ch": "TV2000"},
}


def playlist_entries(path):
    pending = None
    with path.open(encoding="utf-8-sig", errors="replace") as playlist:
        for line in playlist:
            line = line.strip()
            if line.startswith("#EXTINF:"):
                match = re.search(r'\btvg-id="([^"]+)"', line)
                name = line.rsplit(",", 1)[-1].strip()
                pending = {
                    "id": match.group(1) if match else "",
                    "name": name,
                }
            elif pending and line and not line.startswith("#"):
                pending["url"] = line
                yield pending
                pending = None


def is_vodafone(url):
    return (urlsplit(url).hostname or "").lower() == VODAFONE_HOST


def requested_channels(adult_playlist, main_playlist):
    targets = {}
    for entry in playlist_entries(adult_playlist):
        channel_id = entry["id"]
        if channel_id and (
            channel_id == PENTHOUSE_ID or not is_vodafone(entry["url"])
        ):
            targets.setdefault(channel_id, entry["name"])

    tv2000 = next(
        (entry for entry in playlist_entries(main_playlist) if entry["id"] == TV2000_ID),
        None,
    )
    if tv2000 is None:
        raise ValueError(f"Não encontrei o tvg-id {TV2000_ID!r} na lista principal.")
    targets[TV2000_ID] = tv2000["name"]
    if not targets:
        raise ValueError("Não encontrei canais elegíveis nas playlists.")
    return targets


def read_feed(feed_code, targets):
    source_map = {
        source_id: target_id
        for source_id, target_id in SOURCE_IDS_BY_FEED[feed_code].items()
        if target_id in targets
    }
    if not source_map:
        return {}, {}

    request = Request(
        FEED_URL.format(feed_code),
        headers={"User-Agent": "Mozilla/5.0 (compatible; LPRTVN-EPG/1.0)"},
    )
    source_names = {}
    programmes = {target_id: [] for target_id in source_map.values()}
    declared_sources = set()

    with urlopen(request, timeout=90) as response:
        with gzip.GzipFile(fileobj=response) as xml_stream:
            stack = []
            for event, element in ET.iterparse(
                xml_stream, events=("start", "end")
            ):
                if event == "start":
                    stack.append(element)
                    continue

                tag = element.tag.rsplit("}", 1)[-1]
                if tag == "channel":
                    source_id = element.get("id")
                    if source_id in source_map:
                        target_id = source_map[source_id]
                        declared_sources.add(source_id)
                        display_name = next(
                            (
                                " ".join("".join(name.itertext()).split())
                                for name in element.findall("display-name")
                                if "".join(name.itertext()).strip()
                            ),
                            "",
                        )
                        if display_name:
                            source_names[target_id] = display_name
                elif tag == "programme":
                    source_id = element.get("channel")
                    target_id = source_map.get(source_id)
                    if target_id and source_id in declared_sources:
                        programme = copy.deepcopy(element)
                        programme.set("channel", target_id)
                        programmes[target_id].append(programme)

                if tag in {"channel", "programme"}:
                    element.clear()
                    if len(stack) > 1:
                        stack[-2].remove(element)
                stack.pop()

    return source_names, programmes


def build_guide(targets):
    source_names = {}
    programmes = {channel_id: [] for channel_id in targets}
    for feed_code in SOURCE_IDS_BY_FEED:
        names, feed_programmes = read_feed(feed_code, targets)
        source_names.update(names)
        for channel_id, entries in feed_programmes.items():
            programmes[channel_id].extend(entries)

    missing = [
        channel_id for channel_id, entries in programmes.items() if not entries
    ]
    if missing:
        raise ValueError(
            "Não encontrei programação para estes tvg-id: " + ", ".join(missing)
        )

    root = ET.Element("tv", {"source-info-name": "LPRTVN combined EPG"})
    for channel_id, playlist_name in targets.items():
        channel = ET.SubElement(root, "channel", {"id": channel_id})
        ET.SubElement(channel, "display-name").text = playlist_name
        source_name = source_names.get(channel_id)
        if source_name and source_name != playlist_name:
            ET.SubElement(channel, "display-name").text = source_name

    for channel_id, entries in programmes.items():
        entries.sort(key=lambda programme: programme.get("start", ""))
        for programme in entries:
            root.append(programme)
    return root, programmes


def write_gzip_xml(root, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("wb") as raw_file:
        with gzip.GzipFile(
            filename="", mode="wb", fileobj=raw_file, mtime=0
        ) as compressed:
            ET.ElementTree(root).write(
                compressed, encoding="utf-8", xml_declaration=True
            )


def main():
    cli = argparse.ArgumentParser(
        description="Gera um único XMLTV.gz para adultos sem EPG Vodafone e TV2000."
    )
    cli.add_argument(
        "--adult-playlist",
        type=Path,
        default=ROOT / "LPRTVN18.m3u",
        help="Playlist dos canais adultos.",
    )
    cli.add_argument(
        "--main-playlist",
        type=Path,
        default=ROOT / "LPRTVN.m3u",
        help="Playlist principal, usada para encontrar o TV2000.",
    )
    cli.add_argument(
        "-o",
        "--output",
        type=Path,
        default=ROOT / "Tools" / "CreateM3U" / "epg_adultos_tv2000.xml.gz",
        help="Ficheiro XMLTV.gz de saída.",
    )
    args = cli.parse_args()

    try:
        targets = requested_channels(args.adult_playlist, args.main_playlist)
        guide, programmes = build_guide(targets)
        write_gzip_xml(guide, args.output)
    except (OSError, URLError, ET.ParseError, ValueError) as error:
        print(f"Erro: {error}", file=sys.stderr)
        return 1

    print(f"XMLTV criado: {args.output}")
    for channel_id, entries in programmes.items():
        print(f"  {channel_id}: {len(entries)} programas")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
