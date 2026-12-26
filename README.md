# laborlaw

A free, open source web app that answers English and Taglish questions about dismissal under the Philippine Labor Code.

This is legal information, not legal advice.

The code is MIT licensed. The license does not cover the legal text.

## Free hosting limits

The target host has 512 MB of memory and about 0.1 CPU. Vector search stays on only if the container stays up, peaks under 420,000,000 bytes and embeds one short query in under 3,000 ms.

On 2026-12-26 a local container with these limits peaked at 275,714,048 bytes, embedded the query in 6 ms and took about 40 seconds to start. `USE_VECTORS` in `src/laborlaw/settings.py` therefore stays `True`. This has not been confirmed on the real host. To measure it again:

```bash
docker build -t laborlaw .
docker run -d --name mem --memory=512m --memory-swap=512m --cpus=0.1 -p 8000:8000 laborlaw
curl -s localhost:8000/healthz
docker exec mem cat /sys/fs/cgroup/memory.peak
```
