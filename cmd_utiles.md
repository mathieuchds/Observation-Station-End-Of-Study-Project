ssh -i ~/.ssh/gumapi5_ed25519 -o IdentitiesOnly=yes gumapi@gumapi.local

## Accès via Tailscale

```bash
ssh -i ~/.ssh/gumapi5_ed25519 -o IdentitiesOnly=yes gumapi@100.122.16.23
STATION_PI_REMOTE=gumapi@100.122.16.23 ./launch_station.sh
```
