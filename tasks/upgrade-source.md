# Playbook: Upgrade Secondary Compendium to Primary Source (`upgrade_secondary`)
1. Inspect the secondary source in `data/sources/` (`is_primary: false`).
2. Follow its citation to the original statistical agency, peer-reviewed paper, or statutory release.
3. Register the primary source in `sources` with `is_primary: true` and `archive_url` or `doi`.
4. Append a new primary-cited observation (or supersede the secondary-only record if the primary release reveals exact precision/bounds).
