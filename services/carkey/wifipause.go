package main

// The device's own Wi-Fi client on 2.4 GHz (Settings > Connections > Backup Wi-Fi, a USB stick next to
// the board) keeps the car's Bluetooth LE connection from being established: the controller connects,
// then nothing gets through in the first connection events and the link ends with "Connection Failed
// to be Established" (0x3e), which BlueZ reports as le-connection-abort-by-local. Seen on the car's
// CM4 parked at home (Dec 2026): with that Wi-Fi off, connections went through; with it on, none did.
// An established link held with it on. So when a connection ends that way while such a Wi-Fi is
// connected, it is paused (NetworkManager disconnects it) for one more try, and connected again right
// after: once per wifiPauseEvery at most, so a car that does not answer never keeps the home Wi-Fi
// off. The car's hotspot (the AP, unmanaged by NetworkManager) and the LTE stick are never touched.

import (
	"context"
	"log"
	"os/exec"
	"strconv"
	"strings"
	"time"
)

const wifiPauseEvery = 5 * time.Minute

// nmcli runs NetworkManager's command line (tests replace it)
var nmcli = func(ctx context.Context, args ...string) (string, error) {
	cctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	out, err := exec.CommandContext(cctx, "nmcli", args...).Output()
	return string(out), err
}

// connectAborted: the failure the device's 2.4 GHz Wi-Fi causes
func connectAborted(err error) bool {
	return err != nil && strings.Contains(err.Error(), "le-connection-abort-by-local")
}

// splitTerse splits one line of nmcli's terse output (fields separated by ':', a ':' in a value
// written as '\:')
func splitTerse(line string) []string {
	var out []string
	var cur strings.Builder
	esc := false
	for _, r := range line {
		switch {
		case esc:
			cur.WriteRune(r)
			esc = false
		case r == '\\':
			esc = true
		case r == ':':
			out = append(out, cur.String())
			cur.Reset()
		default:
			cur.WriteRune(r)
		}
	}
	return append(out, cur.String())
}

// wifi24 lists the Wi-Fi client interfaces NetworkManager has connected on 2.4 GHz
func wifi24(ctx context.Context) []string {
	out, err := nmcli(ctx, "-t", "-f", "DEVICE,TYPE,STATE", "device")
	if err != nil {
		return nil
	}
	var devs []string
	for _, line := range strings.Split(strings.TrimSpace(out), "\n") {
		f := splitTerse(line)
		if len(f) < 3 || f[1] != "wifi" || f[2] != "connected" {
			continue
		}
		list, err := nmcli(ctx, "-t", "-f", "IN-USE,FREQ", "device", "wifi", "list", "ifname", f[0], "--rescan", "no")
		if err != nil {
			continue
		}
		for _, l := range strings.Split(strings.TrimSpace(list), "\n") {
			w := splitTerse(l)
			if len(w) < 2 || strings.TrimSpace(w[0]) != "*" {
				continue
			}
			mhz, err := strconv.Atoi(strings.Fields(w[1] + " 0")[0])
			if err == nil && mhz >= 2400 && mhz < 2500 {
				devs = append(devs, f[0])
			}
			break
		}
	}
	return devs
}

type wifiPause struct {
	last time.Time
}

// pause disconnects the 2.4 GHz Wi-Fi clients when the last pause is long enough ago; the
// interfaces paused (none: nothing to retry)
func (w *wifiPause) pause(ctx context.Context) []string {
	if !w.last.IsZero() && time.Since(w.last) < wifiPauseEvery {
		return nil
	}
	devs := wifi24(ctx)
	if len(devs) == 0 {
		return nil
	}
	w.last = time.Now()
	var paused []string
	for _, d := range devs {
		if _, err := nmcli(ctx, "device", "disconnect", d); err == nil {
			paused = append(paused, d)
		}
	}
	if len(paused) > 0 {
		log.Printf("Wi-Fi %s on 2.4 GHz paused to connect to the car (it keeps Bluetooth from connecting)", strings.Join(paused, ", "))
		time.Sleep(time.Second) // the radio quiet before the next try
	}
	return paused
}

// resume connects the paused interfaces again (NetworkManager picks the network, as it did)
func (w *wifiPause) resume(devs []string) {
	for _, d := range devs {
		if _, err := nmcli(context.Background(), "device", "connect", d); err != nil {
			log.Printf("Wi-Fi %s did not connect again: %v", d, err)
		}
	}
	if len(devs) > 0 {
		log.Printf("Wi-Fi %s connected again", strings.Join(devs, ", "))
	}
}
