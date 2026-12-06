---
type: Decision Record
title: The discography comes from MusicBrainz, not from Lidarr
description: Nauta reads an artist's albums, singles and EPs from MusicBrainz directly and downloads missing ones through the MeTube it already uses, instead of asking a Lidarr server, so no further server, login or certificate is needed.
tags: [decision, discography, musicbrainz, lidarr, downloads]
generated: { by: claude-code/2.1.337, at: 2026-12-06T20:00:00Z }
sources:
  - id: issue
    resource: https://github.com/nexumia-de/nauta/issues/81
    title: Issue #81, artist discography
---

# The discography comes from MusicBrainz, not from Lidarr

## Context

Issue #81 first planned to read the discography from the owner's Lidarr
[^issue]. Lidarr itself only mirrors MusicBrainz, needs its own address,
API key and, behind the owner's proxy, its own login. Most Navidrome
users have no Lidarr. The owner asked what is better long term: one
setup, not another login.

## Decision

Nauta asks MusicBrainz's public web service and the Cover Art Archive
directly ([discography](../discography.md)). Missing releases are found
on YouTube Music and downloaded through the user's MeTube, as on the
Find New Music page. A Lidarr the owner runs keeps working on the server
side (it tags and files downloads), but Nauta does not talk to it.

## Consequences

- Works for every user with nothing to set up; offline the page shows the
  library albums as before.
- MusicBrainz allows one request per second: opening an artist takes one
  or two seconds for the discography to appear; answers are cached for
  the session.
- A release MusicBrainz doesn't know is not shown; library albums that
  are no release still are.
