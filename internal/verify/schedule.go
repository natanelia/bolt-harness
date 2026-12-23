package verify

import "context"

// schedule admits checks in plan order when they fit. Small checks can use
// capacity left idle by a larger pending check. Each job holds its reservation
// across checkout, execution, baseline comparison and cleanup.
func schedule(ctx context.Context, jobs, budget int, checks []Check, run func(int)) {
	pending := make([]int, len(checks))
	for i := range pending {
		pending[i] = i
	}
	done := make(chan int, jobs)
	running := 0
	for len(pending) > 0 || running > 0 {
		if ctx.Err() != nil {
			pending = nil
		}
		for running < jobs && len(pending) > 0 {
			next := -1
			for k, i := range pending {
				if checks[i].weight() <= budget {
					next = k
					break
				}
			}
			if next < 0 {
				break
			}
			i := pending[next]
			pending = append(pending[:next], pending[next+1:]...)
			budget -= checks[i].weight()
			running++
			go func() { run(i); done <- i }()
		}
		if running == 0 {
			return
		}
		budget += checks[<-done].weight()
		running--
	}
}
