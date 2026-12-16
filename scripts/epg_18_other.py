#!/usr/bin/env python3
"""Build one gzipped XMLTV guide for non-Vodafone adult channels and TV2000."""

import argparse
import copy
import gzip
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
FEED_URL = "https://epgshare01.online/epgshare01/epg_ripper_{}.xml.gz"

# Each feed source ID is mapped to the desired playlist tvg-id.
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


def read_feed(feed_code):
    source_map = SOURCE_IDS_BY_FEED[feed_code]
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


def build_guide():
    targets = dict.fromkeys(
        target_id
        for source_map in SOURCE_IDS_BY_FEED.values()
        for target_id in source_map.values()
    )
    source_names = {}
    programmes = {channel_id: [] for channel_id in targets}
    for feed_code in SOURCE_IDS_BY_FEED:
        names, feed_programmes = read_feed(feed_code)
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
    for channel_id in targets:
        channel = ET.SubElement(root, "channel", {"id": channel_id})
        source_name = source_names.get(channel_id)
        ET.SubElement(channel, "display-name").text = source_name or channel_id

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
        "-o",
        "--output",
        type=Path,
        default=ROOT / "EPG" / "epg_18_other.xml.gz",
        help="Ficheiro XMLTV.gz de saída.",
    )
    args = cli.parse_args()

    try:
        guide, programmes = build_guide()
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
