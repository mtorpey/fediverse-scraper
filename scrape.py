import re
import requests
import sys

from pypersist import persist

SERVER_INFO = "/api/v2/instance"
PEERS = "/api/v1/instance/peers"
BLOCKED_DOMAIN_PATTERNS = [
    r".*\.activitypub-troll\.cf",  # spam host
    r".*@.*",                      # specific username
]


class NotMastodonException(Exception):
    pass


@persist(funcname="get_api")
def get_api_live(domain, endpoint):
    raise RuntimeError  # TEMP: paranoid
    url = f"https://{domain}{endpoint}"
    params = {"timeout": 1}  # I think this does nothing
    resp = requests.get(url=url, params=params, timeout=1)
    data = resp.json()
    return data


def get_api_cached(domain, endpoint):
    # raises KeyError if not there
    return get_api_live.cache[(("domain", domain), ("endpoint", endpoint))]


def number_of_active_users(domain, get_api=get_api_live):
    info = get_api(domain, SERVER_INFO)
    if not (isinstance(info, dict)):
        raise NotMastodonException        
    usage = info.get("usage")
    if not (isinstance(usage, dict) and
            "users" in usage and
            len(usage) == 1 and
            len(usage["users"]) == 1 and
            "active_month" in usage["users"]): # Probably too prescriptive
        raise NotMastodonException
    return usage["users"]["active_month"]


def get_peers(domain, get_api=get_api_live):
    peers = get_api(domain, PEERS)
    if not isinstance(peers, list):
        raise NotMastodonException
    return {peer for peer in peers if not is_blocked_domain(peer)}


def is_blocked_domain(domain):
    for blocked in BLOCKED_DOMAIN_PATTERNS:
        if re.fullmatch(blocked, domain) is not None:
            return True
    return False


@persist
def connections_table(root_domain, minimum_active_users, get_api=get_api_live):
    domains_to_check = {root_domain}
    domains_processed = set()
    instance_info = dict()
    while len(domains_to_check) > 0:
        domain = domains_to_check.pop()
        print("Trying", domain, "...")
        domains_processed.add(domain)
        info = dict()  # info for this instance
        try:
            active_users = number_of_active_users(domain, get_api)
            info["active_users"] = active_users
            if active_users >= minimum_active_users:
                peers = get_peers(domain, get_api)
                info["peers"] = peers
                domains_to_check.update(peers)
                domains_to_check.difference_update(domains_processed)
                print(f"  added {len(peers)} peers")
            info["success"] = True
            instance_info[domain] = info
            print(f"  success! {active_users} users, leaving {len(domains_to_check)} domains to check")
        except (requests.exceptions.RequestException, NotMastodonException, KeyError):
            instance_info[domain] = {"success": False}
            #print(f"Failed to connect to {domain}")
    return instance_info


def print_statistics(table, minimum_active_users):
    success_domains = {d for d in table if table[d]["success"]}
    other_domains = {d for d in table if not table[d]["success"]}
    big_success_domains = {d for d in success_domains if table[d]["active_users"] >= minimum_active_users}
    
    print("domain,num_active_users,num_major_connections,total_connections")
    for domain in big_success_domains:
        num_users = table[domain]["active_users"]
        total_connections = len(table[domain]["peers"])
        major_connections = table[domain]["peers"].intersection(big_success_domains)
        num_major_connections = len(major_connections)
        #print(f"{domain} - {num_users} active users - connected to {num_major_connections}/{len(big_success_domains)} big domains, {total_connections} total")
        print(domain, num_users, num_major_connections, total_connections, sep=",")
    print()

    print(len(table), "domains")
    print(" ", len(success_domains), "Mastodon domains contacted successfully")
    print("    ", len(big_success_domains), "with over", minimum_active_users, "users")
    print(" ", len(other_domains), "other domains")

    # Print graph for GAP
    names = sorted(big_success_domains, key=lambda d: table[d]["active_users"], reverse=True)
    adj = [[] for _ in names]
    for i in range(len(names)):
        domain = names[i]
        peers = table[domain]["peers"].intersection(big_success_domains)
        for peer in peers:
            j = names.index(peer)
            adj[i].append(j + 1)  # Note: index from 1 in GAP
    with open("fedi.g", "w") as f:
        names_str = "[" + ", ".join([f'"{d}"' for d in names]) + "]"
        f.write(f"gr := Digraph({adj});\n")
        f.write(f"SetDigraphVertexLabels(gr, {names_str});\n")
    



#get_api.cache.clear()
if __name__ == '__main__':
    root_domain = sys.argv[1]
    minimum_active_users = int(sys.argv[2])
    table = connections_table(root_domain, minimum_active_users, get_api=get_api_cached)
    print_statistics(table, minimum_active_users)
