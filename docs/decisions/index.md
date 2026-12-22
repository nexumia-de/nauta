# Decisions

* [App name Nauta](app-name.md) - Latin for sailor, a nod to Navidrome without its name.
* [AGPL-3.0 licence](license.md) - Like Cirro and Ephyra.
* [Credentials in form bodies](form-post-credentials.md) - Token authentication in POST bodies, password in the keyring, local address only on listed home networks.
* [New music through MeTube](metube-downloads.md) - Search and downloads run in the user's own MeTube, searched through its /browse.
* [No share links](no-share-links.md) - Behind the owner's mutual TLS a Navidrome share link opens for nobody else, and making it open would need a public path past the client certificate.
* [YouTube Music searched from the phone](youtube-music-search.md) - MeTube's /browse can't list albums and playlists and gives songs without their artist (#67), so the phone asks YouTube Music's web API for songs, albums and playlists; YouTube's videos and every download stay with MeTube.
* [Play on another device and listen together](connect-and-listen-together.md) - Nauta's own small sync service next to Navidrome, signed in with the Navidrome account, reached like MeTube; one state per group, scheduled starts, drift corrected by a seek. Not a Navidrome plugin: they can't serve an endpoint.
* [Discography from MusicBrainz](musicbrainz-discography.md) - Not from Lidarr: no further server or login; missing releases download through MeTube.
