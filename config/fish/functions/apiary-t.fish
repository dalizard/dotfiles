function apiary-t
    set -l root /tmp/apiary-transcripts
    set -q APIARY_TRANSCRIPT_ROOT; and set root $APIARY_TRANSCRIPT_ROOT
    set -l filter .; test -n "$argv[1]"; and set filter $argv[1]
    set -l run_id (command ls -t $root | head -1)
    jq $filter $root/$run_id/transcript.json
    echo "run_id: $run_id" >&2
end
