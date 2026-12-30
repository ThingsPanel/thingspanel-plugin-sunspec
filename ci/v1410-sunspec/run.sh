#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
CI="$(cd "$(dirname "$0")" && pwd -P)"
# Current default pins deliberately HOLD, before any Docker/API/credential use.
python3 "$CI/preflight.py" "${TP819_PINS:-$CI/pins.HOLD.json}" "${TP819_SOURCE:-}" "${TP819_FIXTURE:-}" "${TP819_EXPECTED:-}" "${TP819_CATALOG:-}" "${TP819_CONTRACT_REVIEW:-}"
REPO="$(cd "$TP819_SOURCE" && pwd -P)"
BASE="$(dirname "$TP819_LAB_DIR")"
test ! -e "$BASE"
mkdir -m 700 -p "$TP819_LAB_DIR" "$TP819_EVIDENCE" "$BASE/private"
E="$TP819_EVIDENCE/acceptance.txt"
: > "$E"
STAGE=initialization
note(){ printf '%s\n' "$*" | tee -a "$E"; }
step(){ STAGE="$1"; shift; note "START $STAGE"; "$@" > "$BASE/private/$STAGE.log" 2>&1; note "PASS $STAGE"; }
finish(){
 rc=$?;set +e
 if ((rc));then note "FAIL $STAGE exit=$rc; private logs withheld";fi
 if [[ -f "$BASE/private/exact-candidate-peer-network.log" ]]; then
  grep -E '^FAIL PEER GATE (network-inspect|network-topology|bridge-filter-read|bridge-filter-modprobe|bridge-filter-enable|bridge-filter-readback|candidate-inspect|candidate-network|candidate-image|candidate-rootless|compose-backend|backend-network|backend-alias|compose-broker-owner|broker-owner-network|broker-owner-alias|compose-mosquitto|mosquitto-namespace|fixture-inspect|fixture-network|fixture-ip|peer-uniqueness|iptables-chain-create|iptables-rule-add|iptables-jump|iptables-readback|peer-journal|preflight-input|unexpected)$' "$BASE/private/exact-candidate-peer-network.log" >> "$E" || true
 fi
 for f in actual-owner-install actual-owner-bind actual-owner-readback; do
  [[ ! -f "$BASE/private/$f.log" ]] || grep -E '^PASS GATE (missing target pending configuration zero wire|owner voucher form excludes target and secrets|owner wrong reference and opt out no wire|exact enabled rootless image and zero preaccess wire|foreign wrong authorization has no wire|foreign copied reference and forged binding no wire or telemetry|ordinary owner discovery binding and foreign denial|actual current|actual history|actual online|foreign owner no current or history|independent FC03 counts and no nonread requests|unbind and access revoke no subsequent reads|normal disable and no running candidate|backend Agent logs do not contain fixture secrets)$' "$BASE/private/$f.log" >> "$E" || true
 done
 if [[ -f "$BASE/private/actual-license-closure.log" ]]; then
  grep -E '^PASS GATE actual installed rootless license closure source=53 toolchain=[0-9]+ total=[0-9]+ go version go1\.26(\.[0-9]+)? linux/amd64 binary_sha256=[0-9a-f]{64}$' "$BASE/private/actual-license-closure.log" >> "$E" || true
  grep -E '^FAIL LICENSE GATE (runtime-guard|source-map|installed-container|builder-toolchain|builder-container|runtime-license-copy|builder-original-copy|closure-compare|binary-check|builder-staged-check)$' "$BASE/private/actual-license-closure.log" >> "$E" || true
 fi
 # Stop exact project test candidate only; network stays denied if teardown uncertain.
 if [[ -f "$TP819_LAB_DIR/sunspec-private.json" ]];then
  python3 - "$TP819_LAB_DIR/sunspec-private.json" <<'PY' >/dev/null 2>&1
import json,sys,os,re,subprocess
cid=json.load(open(sys.argv[1]))['cid'];p=os.environ['TP819_PROJECT']
assert re.fullmatch('[0-9a-f]{64}',cid)
x=json.loads(subprocess.check_output(['docker','inspect',cid]))[0]
assert x['Image']==subprocess.check_output(['docker','image','inspect',p+'-sunspec:local','--format','{{.Id}}'],text=True).strip()
assert p+'_thingspanel_network' in x['NetworkSettings']['Networks']
subprocess.run(['docker','rm','-f',cid],check=True)
PY
 fi
 docker rm -f "$TP819_PROJECT-simulator" "tp-agent-$TP819_PROJECT" >/dev/null 2>&1 || true
 if [[ -f "$TP819_LAB_DIR/docker-compose.yml" && -f "$TP819_LAB_DIR/.env" ]];then
  (cd "$TP819_LAB_DIR";docker compose down --volumes --remove-orphans) >/dev/null 2>&1 || true
 fi
 if running=$(docker ps -q --filter "network=${TP819_PROJECT}_thingspanel_network" 2>/dev/null) && [[ -z "$running" ]];then
  if [[ -f "$BASE/private/peer-fence.json" ]];then
   python3 - "$BASE/private/peer-fence.json" <<'PY' >/dev/null 2>&1
import json,sys,subprocess
p=json.load(open(sys.argv[1]));base=['iptables','--wait','10'];jump=['DOCKER-USER','-s',p['source'],'-m','comment','--comment',p['tag'],'-j',p['chain']]
if subprocess.run(base+['-C']+jump).returncode==0:subprocess.run(base+['-D']+jump,check=True)
subprocess.run(base+['-F',p['chain']],check=True);subprocess.run(base+['-X',p['chain']],check=True)
PY
  fi
  if [[ -f "$BASE/private/egress-deny-installed" ]];then
   iptables -D DOCKER-USER -s 172.31.219.0/24 ! -d 172.31.219.0/24 -m comment --comment "$TP819_PROJECT-sun-only" -j REJECT >/dev/null 2>&1 || true
  fi
 fi
 rm -rf -- "$BASE/private" "$TP819_LAB_DIR"
 exit "$rc"
}
trap finish EXIT
cp "$TP819_PINS" "$BASE/private/pins.json"
cp "$TP819_FIXTURE" "$BASE/private/registers.json"
cp "$TP819_EXPECTED" "$BASE/private/fixture-expected.json"
cp "$TP819_CATALOG" "$BASE/private/catalog-source.json"
note 'SunSpec synthetic stock service acceptance only; no real devices or publication'
note "candidate source $(git -C "$REPO" rev-parse HEAD) tree $(git -C "$REPO" show -s --format=%T HEAD)"
# P079 exact boot/script prefix, same official image/Agent pins.
source "$CI/official_stock_prefix.sh"
STAGE=fixture-material
mkdir -m 700 "$BASE/private/image-context"
git -C "$REPO" archive --format=tar HEAD | tar -xf - -C "$BASE/private/image-context"
step build-license-builder docker build --platform linux/amd64 --target build -t "$TP819_PROJECT-sunspec:builder" "$BASE/private/image-context"
step build-local-image docker build --platform linux/amd64 -t "$TP819_PROJECT-sunspec:local" "$BASE/private/image-context"
IMAGE=$(docker image inspect "$TP819_PROJECT-sunspec:local" --format '{{.Id}}')
[[ "$IMAGE" =~ ^sha256:[0-9a-f]{64}$ ]]
step build-simulator env GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go build -trimpath -o "$BASE/private/simulator" "$CI/fixture_server.go"
chmod 755 "$BASE/private/simulator"; chmod 444 "$BASE/private/registers.json"
step start-simulator docker run -d --name "$TP819_PROJECT-simulator" --network "${TP819_PROJECT}_thingspanel_network" --ip 172.31.219.240 --user 65534:65534 --read-only --cap-drop ALL --security-opt no-new-privileges --tmpfs /run/counters:uid=65534,gid=65534,mode=0700 --mount "type=bind,source=$BASE/private/simulator,target=/app,readonly" --mount "type=bind,source=$BASE/private/registers.json,target=/fixture/registers.json,readonly" --entrypoint /app alpine@sha256:bc21487101ae47172509130ee1092cc273a831968d64b617776d1f69c81e42ab
STAGE=isolated-network
python3 - <<'PY'
import json,os,subprocess
p=os.environ['TP819_PROJECT'];n=json.loads(subprocess.check_output(['docker','network','inspect',p+'_thingspanel_network']))[0];assert n['IPAM']['Config'][0]['Subnet']=='172.31.219.0/24' and not n.get('EnableIPv6')
s=json.loads(subprocess.check_output(['docker','inspect',p+'-simulator']))[0];assert s['NetworkSettings']['Networks'][n['Name']]['IPAddress']=='172.31.219.240' and not s['HostConfig'].get('PortBindings')
PY
iptables -I DOCKER-USER -s 172.31.219.0/24 ! -d 172.31.219.0/24 -m comment --comment "$TP819_PROJECT-sun-only" -j REJECT
touch "$BASE/private/egress-deny-installed"
iptables -C DOCKER-USER -s 172.31.219.0/24 ! -d 172.31.219.0/24 -m comment --comment "$TP819_PROJECT-sun-only" -j REJECT
note 'PASS disposable subnet external egress denied, fixture not exposed'
note "test-only exact candidate local image $IMAGE"
step lab-signing-key openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$BASE/private/trust/lab-only-key.pem"
step lab-public-root openssl pkey -in "$BASE/private/trust/lab-only-key.pem" -pubout -out "$BASE/private/trust/lab-only-root.pem"
python3 - "$BASE/private/catalog-source.json" "$BASE/private/catalog-entry.json" "$IMAGE" <<'PY'
import json,sys
p=json.load(open(sys.argv[1]));p.pop('delivery',None);p['image_id']=sys.argv[3];p['image_platform']='linux/amd64';p['version']='2.0.0-lab.a83ebf1';json.dump(p,open(sys.argv[2],'w'))
PY
step lab-sign-catalog python3 tools/plugin_catalog.py publish --key "$BASE/private/trust/lab-only-key.pem" --out "$BASE/private/catalog" --version "$TP819_PROJECT" --plugin-file "$BASE/private/catalog-entry.json"
step lab-verify-catalog python3 tools/plugin_catalog.py verify --trust-root "$BASE/private/trust/lab-only-root.pem" --catalog "$BASE/private/catalog/plugin-catalog.json"
step start-official-agent python3 tools/agent_host.py up --stack-dir "$PWD" --agent-dir "$PWD/.tp-agent" --agent-bin "$BASE/private/tp-agent-linux-amd64" --catalog "$BASE/private/catalog/plugin-catalog.json" --trust-root "$BASE/private/trust/lab-only-root.pem" --agent-image 'registry.cn-hangzhou.aliyuncs.com/thingspanel/thingspanel-go@sha256:eb1409e8804845420f634a74c314ffc6debd580e52c19d4e6ce8cb8d8e7b0281' --network "${TP819_PROJECT}_thingspanel_network" --defer-scope-watcher
git -C "$REPO" rev-parse HEAD > "$BASE/private/scope-preflight.ok"
step actual-owner-install python3 "$CI/owner_probe.py" install
step actual-license-closure python3 "$CI/verify_runtime_licenses.py"
step exact-candidate-peer-network python3 "$CI/apply_candidate_peer_fence.py"
step actual-owner-bind python3 "$CI/owner_probe.py" bind
step refresh-broker-scope python3 tools/scope_sync.py once --stack-dir "$PWD"
step actual-owner-readback python3 "$CI/owner_probe.py" readback
note 'PASS fixed synthetic owner stock gates; no hardware or formal release'
