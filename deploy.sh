#!/bin/bash

HOST=lapras
REMOTE_DIR=/mnt/Pool1/container

usage() {
  cat <<EOF
Usage: deploy.sh <SIF_FILE> [LINK_FILE] [--host HOST] [--dir REMOTE_DIR]

Deploys a .sif container image to HOST:REMOTE_DIR and points a stable
symlink at it.

Arguments:
  SIF_FILE    Path to the local .sif file to upload.
  LINK_FILE   Name of the symlink to (re)create on HOST pointing at the
              uploaded file. Optional: if omitted and SIF_FILE's basename
              ends in ".YYYY_MM_DD.sif" (e.g. tcae.amd64_cpu.int.2026_12_09.sif),
              LINK_FILE is derived by dropping the date (-> tcae.amd64_cpu.int.sif).
              If it can't be derived, the link step is skipped.

Options:
  --host HOST       Remote host to deploy to (default: ${HOST}).
  --dir REMOTE_DIR  Remote directory to deploy into (default: ${REMOTE_DIR}).
  -h, --help        Show this help and exit.
EOF
}

POSITIONAL=()
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --host)
      HOST=$2
      shift 2
      ;;
    --dir)
      REMOTE_DIR=$2
      shift 2
      ;;
    *)
      POSITIONAL+=("$1")
      shift
      ;;
  esac
done
set -- "${POSITIONAL[@]}"

if [ -z "$1" ]; then
  usage >&2
  exit 1
fi

SIF_FILE=$1
LINK_FILE=$2

if [ -f "$SIF_FILE" ]; then
  echo "Sif file: $SIF_FILE"
else
  echo "Missing file $SIF_FILE"
  exit 1
fi
SIF_NAME=$(basename ${SIF_FILE})
echo "SIF_NAME: ${SIF_NAME}"

if [ -z "$LINK_FILE" ] && [[ "$SIF_NAME" =~ ^(.+)\.[0-9]{4}_[0-9]{2}_[0-9]{2}\.sif$ ]]; then
  LINK_FILE="${BASH_REMATCH[1]}.sif"
  echo "Derived link from date-stamped sif name: $LINK_FILE"
fi

if [ -n "$LINK_FILE" ]; then
  echo "Link:     $LINK_FILE"
  LINK_BASE=$(basename ${LINK_FILE} .sif)
  echo "LINK_BASE: ${LINK_BASE}"
else
  echo "Missing name of link"
  LINK_BASE=$(basename ${SIF_NAME} .sif)
  echo "LINK_BASE: ${LINK_BASE}"
fi

SSH="ssh -o RemoteCommand=none"

if [ -n "$LINK_FILE" ]; then
  echo "Removing old link ${LINK_EXISTS}"
  echo "${SSH} ${HOST} 'cd ${REMOTE_DIR} && rm -vf ${LINK_FILE}'"
  ${SSH} ${HOST} "cd ${REMOTE_DIR} && rm -vf ${LINK_FILE}"
fi

echo "Sending file to ${HOST}"
echo "rsync -avP --ignore-times -e '${SSH}' ${SIF_FILE} ${HOST}:${REMOTE_DIR}"
rsync -avP --ignore-times -e "${SSH}" ${SIF_FILE} ${HOST}:${REMOTE_DIR}

if [ -n "$LINK_FILE" ]; then
  echo "Creating new link"
  echo "${SSH} ${HOST} 'cd ${REMOTE_DIR} && ln -s ${SIF_NAME}  ${LINK_FILE}'"
  ${SSH} ${HOST} "cd ${REMOTE_DIR} && ln -s ${SIF_NAME}  ${LINK_FILE}"
fi

echo "Sif files"
echo "${SSH} ${HOST} 'cd ${REMOTE_DIR} && ls -l ${LINK_BASE}*.*'"
${SSH} ${HOST} "cd ${REMOTE_DIR} && ls -l ${LINK_BASE}*.*"

echo "md5sum ${SIF_FILE}"
md5sum ${SIF_FILE}

if [ -n "$LINK_FILE" ]; then
  echo "${SSH} ${HOST} 'cd ${REMOTE_DIR} && ls -l ${LINK_FILE}'"
  ${SSH} ${HOST} "cd ${REMOTE_DIR} && ls -l ${LINK_FILE}"
fi
