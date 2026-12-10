package main

import (
	"os"
	"path/filepath"
	"testing"
	"time"

	"google.golang.org/protobuf/types/known/timestamppb"
)

// fakeClock: setClock records instead of setting; the marks live in a temporary directory
func fakeClock(t *testing.T) (*[]time.Time, string) {
	t.Helper()
	dir := t.TempDir()
	oldSet, oldMark, oldSync, oldSettings, oldGates := setClock, clockMark, timesyncMark, syncSettings, gateSettings
	t.Cleanup(func() {
		setClock, clockMark, timesyncMark, syncSettings, gateSettings = oldSet, oldMark, oldSync, oldSettings, oldGates
	})
	var set []time.Time
	setClock = func(tm time.Time) error { set = append(set, tm); return nil }
	clockMark = filepath.Join(dir, "clock-from-car")
	timesyncMark = filepath.Join(dir, "synchronized")
	syncSettings = filepath.Join(dir, "carsync.json")
	gateSettings = filepath.Join(dir, "gates-settings.json")
	return &set, dir
}

func TestTheSettingOffLeavesTheClockAlone(t *testing.T) {
	set, _ := fakeClock(t)
	if err := os.WriteFile(syncSettings, []byte(`{"follow": true, "carClock": false}`), 0o644); err != nil {
		t.Fatal(err)
	}
	var c carClock
	car := time.Now().Add(15 * time.Hour)
	answer(&c, car)
	time.Sleep(1100 * time.Millisecond)
	answer(&c, car.Add(1100*time.Millisecond))
	if len(*set) != 0 {
		t.Fatal("the clock was set with the setting off")
	}
	if _, err := os.Stat(clockMark); err == nil {
		t.Fatal("mark written with the setting off")
	}
	// on again (or never written: on by default)
	if err := os.WriteFile(syncSettings, []byte(`{"carGps": true}`), 0o644); err != nil {
		t.Fatal(err)
	}
	if !carClockOn() {
		t.Fatal("not on by default")
	}
}

func TestTheGatesAskForTheFastRateOnlyWithTheirSettingOn(t *testing.T) {
	fakeClock(t)
	write := func(s string) {
		if err := os.WriteFile(gateSettings, []byte(s), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	auto := `"gates": {"g1": {"auto": {"enabled": true, "lat": 32.1, "lon": 34.8}}}`
	if gatesAuto() {
		t.Fatal("no settings file: no auto-open")
	}
	write(`{` + auto + `}`)
	if !gatesAuto() {
		t.Fatal("an auto-open gate, the car's position on by default")
	}
	write(`{"carPosition": false, ` + auto + `}`)
	if gatesAuto() {
		t.Fatal("the car's position turned off for the gates")
	}
	write(`{"gates": {"g1": {"auto": {"enabled": true, "lat": null, "lon": null}}}}`)
	if gatesAuto() {
		t.Fatal("a gate without its spot does not open")
	}
}

// answer: one of the car's answers whose time is carAt, taken now on our side (a 100 ms request)
func answer(c *carClock, carAt time.Time) {
	sent := time.Now()
	got := sent.Add(100 * time.Millisecond)
	c.sample(timestamppb.New(carAt), sent, got)
}

func TestTheClockIsSetFromTwoAgreeingAnswersWhenBehind(t *testing.T) {
	set, _ := fakeClock(t)
	var c carClock
	car := time.Now().Add(15 * time.Hour) // the car is 15 h ahead: ours started at its switch-off time
	answer(&c, car)
	if len(*set) != 0 || c.done {
		t.Fatal("one answer is not enough")
	}
	time.Sleep(1100 * time.Millisecond)
	answer(&c, car.Add(1100*time.Millisecond))
	if len(*set) != 1 || !c.done {
		t.Fatalf("set %d times, done %v", len(*set), c.done)
	}
	if d := (*set)[0].Sub(time.Now().Add(15 * time.Hour)); d > time.Second || d < -time.Second {
		t.Fatalf("set %s away from the car's time", d)
	}
	if _, err := os.Stat(clockMark); err != nil {
		t.Fatal("no mark for the app's launcher")
	}
}

func TestAFrozenCarTimeIsNotUsed(t *testing.T) {
	set, _ := fakeClock(t)
	var c carClock
	car := time.Now().Add(15 * time.Hour)
	answer(&c, car)
	time.Sleep(1100 * time.Millisecond)
	answer(&c, car) // the same time again: a stale time, not a clock
	if len(*set) != 0 || c.done {
		t.Fatal("a time that does not run was used")
	}
	if _, err := os.Stat(clockMark); err == nil {
		t.Fatal("mark written")
	}
}

func TestARightClockIsOnlyMarkedAndOneBehindTheCarIsNeverMovedBack(t *testing.T) {
	set, _ := fakeClock(t)
	var c carClock
	answer(&c, time.Now())
	time.Sleep(1100 * time.Millisecond)
	answer(&c, time.Now())
	if len(*set) != 0 || !c.done {
		t.Fatal("a right clock was set")
	}
	if _, err := os.Stat(clockMark); err != nil {
		t.Fatal("a right clock is not marked")
	}

	set, _ = fakeClock(t)
	var b carClock
	answer(&b, time.Now().Add(-time.Hour))
	time.Sleep(1100 * time.Millisecond)
	answer(&b, time.Now().Add(-time.Hour))
	if len(*set) != 0 || !b.done {
		t.Fatal("the clock was moved back")
	}
	if _, err := os.Stat(clockMark); err == nil {
		t.Fatal("a car behind ours was marked as the time")
	}
}

func TestNothingAfterTheNetworkSetTheClock(t *testing.T) {
	set, _ := fakeClock(t)
	if err := os.WriteFile(timesyncMark, nil, 0o644); err != nil {
		t.Fatal(err)
	}
	var c carClock
	answer(&c, time.Now().Add(time.Hour))
	if len(*set) != 0 || !c.done {
		t.Fatal("the car's time was used after the network's")
	}
}
