# API

For other programs: a dashboard, home automation, your own scripts. An administrator creates the key in
**Settings, Access, API keys**. It is shown once, and only its fingerprint is kept.

Each key has a role, the same ones that people have, and it can be limited to the hosts with some tags:

- **Viewer**: reads hosts, runs, reports, vulnerabilities, snapshots and schedules.
- **Operator**: also searches, updates, reboots, goes back to a snapshot and runs approved playbooks.

No key reaches the settings, the people or the SSH keys. What each one does is written in the activity.

## Use it

The key goes in a header. In these examples the application is in `https://updates.example.com`, and the key,
in the variable `KEY`:

```sh
curl -H "Authorization: Bearer $KEY" https://updates.example.com/api/summary
```

| Request | What it is |
|---|---|
| `GET /api/summary` | A few numbers about all the hosts: for a panel |
| `GET /api/metrics` | Each host, in the format of Prometheus |
| `GET /api/hosts` | Each host, with its pending packages |
| `GET /api/runs` | The last runs |
| `GET /api/runs/ID` | One of them, with each host and step |
| `POST /api/runs` | Starts one |
| `POST /api/runs/ID/stop` | Finishes the hosts in progress and does not start more |

To search on two hosts, with the numbers that `/api/hosts` gives. For updating, `kind` is `update`; for
rebooting, `reboot`:

```sh
curl -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"kind": "search", "hosts": [1, 2]}' https://updates.example.com/api/runs
```

It answers with the `id` of the run. An error has its `code` and, when there is more to say, `message`.

These requests will not change within the same main version. The others are the ones of the interface, and they can change.

## Prometheus and Grafana

```yaml
scrape_configs:
  - job_name: updates
    scrape_interval: 5m
    metrics_path: /api/metrics
    scheme: https
    authorization:
      credentials_file: /etc/prometheus/updates.key
    static_configs:
      - targets: [updates.example.com]
```

In Grafana, choose that Prometheus as the source of a panel. Some useful queries:

- `sum(ronda_host_security_packages)`: security updates that are waiting.
- `ronda_host_exploited_vulnerabilities > 0`: hosts to update today.
- `time() - ronda_host_last_search_seconds > 7 * 86400`: hosts not looked at for a week.

## Home Assistant

```yaml
rest:
  - resource: https://updates.example.com/api/summary
    scan_interval: 900
    headers:
      Authorization: !secret updates_key      # Bearer, a space and the key
    sensor:
      - name: Updates waiting
        value_template: "{{ value_json.packages }}"
      - name: Security updates waiting
        value_template: "{{ value_json.security }}"
```
