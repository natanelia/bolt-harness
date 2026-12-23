package cli

import "golang.org/x/sys/windows"

func colorSupported() bool {
	var mode uint32
	return windows.GetConsoleMode(windows.Stdout, &mode) == nil && mode&windows.ENABLE_VIRTUAL_TERMINAL_PROCESSING != 0
}
