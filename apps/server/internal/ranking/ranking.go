// Package ranking holds the one score that orders trends on the public site and in the admin console (ADR-0058).
package ranking

import "math"

// Weights of the three parts of the score. They add up to 1.
const (
	RecentWeight       = 0.50
	InteractionsWeight = 0.25
	PostsWeight        = 0.25
	// MaxScore is the score of a trend that leads all three parts.
	MaxScore = 100
)

// Activity is what the score reads about one trend.
type Activity struct {
	// Recent counts the posts of the 24 hours before the evaluation, Posts those of the whole clustering window.
	Recent int64
	Posts  int64
	// Interactions is the total over the topic's posts; nil when no source reports any, as with press-only topics.
	Interactions *int64
}

// Peaks holds the largest value of each part among the open trends, which is what a trend is measured against.
type Peaks struct {
	Recent       int64
	Posts        int64
	Interactions int64
}

// Raise returns the peaks after also considering one more trend.
//
// @param activity the trend to consider.
// @returns the larger value of each part.
func (p Peaks) Raise(activity Activity) Peaks {
	p.Recent, p.Posts = max(p.Recent, activity.Recent), max(p.Posts, activity.Posts)
	if activity.Interactions != nil {
		p.Interactions = max(p.Interactions, *activity.Interactions)
	}
	return p
}

// PeaksOf returns the largest value of each part.
//
// @param activities the open trends.
// @returns zero peaks when there are none.
func PeaksOf(activities map[string]Activity) Peaks {
	peaks := Peaks{}
	for _, activity := range activities {
		peaks = peaks.Raise(activity)
	}
	return peaks
}

// Scale returns the divisor that maps the logarithm of a part to 0..1; 1 when no trend has any, so the part stays 0.
//
// @param peak the largest value of the part.
func Scale(peak int64) float64 {
	if peak <= 0 {
		return 1
	}
	return math.Log1p(float64(peak))
}

// part places a value between 0 and 1. The logarithm keeps one huge topic from flattening all the others.
func part(value, peak int64) float64 { return math.Log1p(float64(max(value, 0))) / Scale(peak) }

// Score combines the posts of the last 24 hours, the interactions and the posts of the window.
//
// A topic without interactions is scored on the other two parts: a missing number is not a zero.
//
// @param activity the trend.
// @param peaks the largest values among the open trends.
// @returns a score from 0 to MaxScore, rounded to one decimal so what is shown is what orders.
func Score(activity Activity, peaks Peaks) float64 {
	total := RecentWeight*part(activity.Recent, peaks.Recent) + PostsWeight*part(activity.Posts, peaks.Posts)
	weight := RecentWeight + PostsWeight
	if activity.Interactions != nil {
		total += InteractionsWeight * part(*activity.Interactions, peaks.Interactions)
		weight += InteractionsWeight
	}
	return math.Round(MaxScore*total/weight*10) / 10
}
