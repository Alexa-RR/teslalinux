package main

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"
)

// fakeNM: NetworkManager with the given devices and each one's Wi-Fi list; records the commands
func fakeNM(t *testing.T, devices string, lists map[string]string) *[]string {
	t.Helper()
	old := nmcli
	t.Cleanup(func() { nmcli = old })
	var calls []string
	nmcli = func(_ context.Context, args ...string) (string, error) {
		calls = append(calls, strings.Join(args, " "))
		switch {
		case len(args) > 3 && args[3] == "device" && len(args) == 4:
			return devices, nil
		case len(args) > 6 && args[4] == "wifi" && args[5] == "list":
			if l, ok := lists[args[7]]; ok {
				return l, nil
			}
			return "", errors.New("no such device")
		}
		return "", nil
	}
	return &calls
}

func TestOnlyA24GHzWifiClientIsPausedAndBroughtBack(t *testing.T) {
	calls := fakeNM(t, "wlan0:wifi:unmanaged\nwlan1:wifi:connected\neth1:ethernet:connected\nwlan2:wifi:connected\n",
		map[string]string{
			"wlan1": " :5180 MHz\n*:2437 MHz\n :2462 MHz\n",
			"wlan2": "*:5220 MHz\n",
		})
	var w wifiPause
	paused := w.pause(context.Background())
	if len(paused) != 1 || paused[0] != "wlan1" {
		t.Fatalf("paused %v", paused)
	}
	w.resume(paused)
	got := strings.Join(*calls, "\n")
	for _, want := range []string{"device disconnect wlan1", "device connect wlan1"} {
		if !strings.Contains(got, want) {
			t.Fatalf("no %q in\n%s", want, got)
		}
	}
	if strings.Contains(got, "disconnect wlan2") || strings.Contains(got, "wlan0 ") || strings.Contains(got, "eth1") && strings.Contains(got, "disconnect eth1") {
		t.Fatalf("touched another interface:\n%s", got)
	}
}

func TestAPauseAtMostOnceEveryFewMinutes(t *testing.T) {
	fakeNM(t, "wlan1:wifi:connected\n", map[string]string{"wlan1": "*:2412 MHz\n"})
	var w wifiPause
	if len(w.pause(context.Background())) != 1 {
		t.Fatal("first pause")
	}
	if len(w.pause(context.Background())) != 0 {
		t.Fatal("paused again at once")
	}
	w.last = time.Now().Add(-wifiPauseEvery - time.Second)
	if len(w.pause(context.Background())) != 1 {
		t.Fatal("not paused again after the interval")
	}
}

func TestNoWifiOn24GHzNothingPaused(t *testing.T) {
	calls := fakeNM(t, "wlan1:wifi:connected\n", map[string]string{"wlan1": "*:5745 MHz\n"})
	var w wifiPause
	if p := w.pause(context.Background()); len(p) != 0 {
		t.Fatalf("paused %v", p)
	}
	if !w.last.IsZero() {
		t.Fatal("a pause that did nothing counted")
	}
	for _, c := range *calls {
		if strings.Contains(c, "disconnect") {
			t.Fatal(c)
		}
	}
}

func TestTheAbortIsRecognised(t *testing.T) {
	if !connectAborted(errors.New("connecting to the car: le-connection-abort-by-local")) {
		t.Fatal("abort")
	}
	if connectAborted(errors.New("the car's Bluetooth (S..C) was not seen in 20s")) || connectAborted(nil) {
		t.Fatal("other errors")
	}
	if f := splitTerse(`a\:b:wifi:connected`); len(f) != 3 || f[0] != "a:b" {
		t.Fatalf("%q", f)
	}
}
