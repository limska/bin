///usr/bin/true; exec /usr/bin/env go run "$0" "$@"
package main

import (
	"flag"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
)

// dateStampedSif matches names like "base.name.2026_12_09.sif", capturing "base.name".
var dateStampedSif = regexp.MustCompile(`^(.+)\.\d{4}_\d{2}_\d{2}\.sif$`)

func check(msg string, out string, err error) {
	if err != nil {
		fmt.Fprintf(os.Stderr, "%s: %v\n%s\n", msg, err, out)
	} else {
		fmt.Print(out)
	}
}

// CmdMode selects how runCmd handles a command's stdout/stderr.
type CmdMode int

const (
	// CmdLive wires stdout/stderr directly to ours, so progress output
	// (e.g. rsync -P) streams live instead of only appearing after the
	// command exits.
	CmdLive CmdMode = iota
	// CmdBatch captures stdout/stderr and prints them (via check) only
	// after the command exits.
	CmdBatch
)

// runCmd executes a local command and reports success/failure via check
// (using msg), handling output according to mode (CmdLive or CmdBatch).
func runCmd(mode CmdMode, name string, msg string, args ...string) {
	fmt.Printf("Running: %s %s\n", name, strings.Join(args, " "))
	cmd := exec.Command(name, args...)

	var out string
	var err error
	switch mode {
	case CmdLive:
		cmd.Stdout = os.Stdout
		cmd.Stderr = os.Stderr
		err = cmd.Run()
	case CmdBatch:
		var outputBytes []byte
		outputBytes, err = cmd.CombinedOutput() // Captures BOTH stdout and stderr
		out = string(outputBytes)
	}
	check(msg, out, err)
}

const defaultHost = "lapras"
const defaultRemoteDir = "/mnt/Pool1/container"

const usageHeader = `Usage: deploy.go [--host HOST] [--dir REMOTE_DIR] <SIF_FILE> [LINK_FILE]

Deploys a .sif container image to HOST:REMOTE_DIR and points a stable
symlink at it. The upload always overwrites the remote file (rsync
--ignore-times), even if it already matches in size/mtime.

Arguments:
  SIF_FILE    Path to the local .sif file to upload.
  LINK_FILE   Name of the symlink to (re)create on HOST pointing at the
              uploaded file. Optional: if omitted and SIF_FILE's basename
              ends in ".YYYY_MM_DD.sif" (e.g. tcae.amd64_cpu.int.2026_12_09.sif),
              LINK_FILE is derived by dropping the date (-> tcae.amd64_cpu.int.sif).
              If it can't be derived, the link step is skipped.

Options:
`

// printUsage is set by parseArgs so main can reuse the same usage text when
// a required positional argument is missing.
var printUsage func()

// parseArgs parses flags (which must precede the positional SIF_FILE/LINK_FILE
// args, per the stdlib flag package's convention) and returns the remaining
// positional arguments plus the resolved host/dir.
func parseArgs(args []string) (sifFile string, linkFile string, host string, remoteDir string) {
	fs := flag.NewFlagSet("deploy", flag.ExitOnError)
	fs.StringVar(&host, "host", defaultHost, "Remote host to deploy to")
	fs.StringVar(&remoteDir, "dir", defaultRemoteDir, "Remote directory to deploy into")
	fs.Usage = func() {
		fmt.Fprint(fs.Output(), usageHeader)
		fs.PrintDefaults()
	}
	printUsage = fs.Usage
	fs.Parse(args)

	positional := fs.Args()
	if len(positional) < 1 {
		fmt.Fprintln(os.Stderr, "missing SIF_FILE")
		printUsage()
		os.Exit(1)
	}

	sifFile = positional[0]
	// Check if SIF file exists locally
	if _, err := os.Stat(sifFile); err == nil {
		fmt.Printf("Sif file: %s\n", sifFile)
	} else {
		fmt.Fprintf(os.Stderr, "Missing file %s\n", sifFile)
		os.Exit(2)
	}

	if len(positional) > 1 {
		linkFile = positional[1]
	}

	return sifFile, linkFile, host, remoteDir
}

func main() {
	// 1. Argument and Validation Layer
	sifFile, linkFile, host, remoteDir := parseArgs(os.Args[1:])

	// 2. Basename Extraction (mimicking `basename`)
	sifName := filepath.Base(sifFile)
	fmt.Printf("SIF_NAME: %s\n", sifName)

	// Derive the link name from a date-stamped sif name (base.name.YYYY_MM_DD.sif)
	// when no link arg was supplied.
	if linkFile == "" {
		if m := dateStampedSif.FindStringSubmatch(sifName); m != nil {
			linkFile = m[1] + ".sif"
			fmt.Printf("Derived link from date-stamped sif name: %s\n", linkFile)
		}
	}

	// Validate link file text
	var linkBase string
	if linkFile != "" {
		fmt.Printf("Link:     %s\n", linkFile)
		linkBase = filepath.Base(linkFile)
		if strings.HasSuffix(linkBase, ".sif") {
			linkBase = strings.TrimSuffix(linkBase, ".sif")
		}
	} else {
		fmt.Println("Missing name of link")
	}

	// 3. Execution Pipeline

	// lapras's ssh config sets RequestTTY+RemoteCommand for interactive logins;
	// that conflicts with passing a command on the line ("Cannot execute
	// command-line and remote command"), so every scripted call must disable it.
	const sshNoRemoteCmd = "-o RemoteCommand=none"
	sshRunCmd := func(remoteShellCmd string, msg string) {
		runCmd(CmdBatch, "ssh", msg, "-o", "RemoteCommand=none", host, remoteShellCmd)
	}
	// rsyncRunCmd uploads localFile into remoteDir on host, streamed so -P
	// progress shows live, forcing the transfer even if the remote file
	// already matches in size/mtime.
	rsyncRunCmd := func(localFile string, msg string) {
		sshOpt := "ssh " + sshNoRemoteCmd
		dest := host + ":" + remoteDir
		runCmd(
			CmdLive, "rsync", msg, "-avP", "--ignore-times",
			"-e", sshOpt,
			localFile,
			dest,
		)
	}

	// Step A: Remove old link via SSH
	// Note: Running multiple operations over SSH is safest when joined into one shell command string
	if linkFile != "" {
		sshRemoveCmd := fmt.Sprintf("cd %s && rm -vf %s", remoteDir, linkFile)
		sshRunCmd(sshRemoveCmd, "Error removing old link")
	}

	// Step B: Send file to remote host via rsync (streamed, so -P progress shows live)
	fmt.Printf("Sending file to %s\n", host)
	rsyncRunCmd(sifFile, "Rsync failed")

	// Step C: Create new symlink via SSH
	if linkFile != "" {
		fmt.Println("Creating new link")
		sshLinkCmd := fmt.Sprintf("cd %s && ln -s %s %s", remoteDir, sifName, linkFile)
		sshRunCmd(sshLinkCmd, "Error creating link")
	}

	// Step D: List Sif files matching base name via SSH
	if linkBase != "" {
		fmt.Println("Sif files")
		sshListCmd := fmt.Sprintf("cd %s && ls -ltr %s*.*", remoteDir, linkBase)
		sshRunCmd(sshListCmd, "Error listing files")
	}

	// Step E: Local md5sum calculation
	runCmd(CmdBatch, "md5sum", "Error calculating md5sum", sifFile)

	// Step F: Final confirmation of link target via SSH
	if linkFile != "" {
		sshConfirmCmd := fmt.Sprintf("cd %s && ls -l %s", remoteDir, linkFile)
		sshRunCmd(sshConfirmCmd, "Error confirming link")
	}
}
