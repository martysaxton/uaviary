#include "SampleFlight.h"
#include "ViewerPlaybackClock.h"

#if WITH_DEV_AUTOMATION_TESTS

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerPauseClockTest, "Uaviary.Viewer.PauseClock", ViewerTests::Flags)
bool FViewerPauseClockTest::RunTest(const FString&)
{
	double Time = 1.;
	bool bPaused = false;
	auto Advance = [&](bool bCovered, bool bContact = false)
	{
		AdvanceViewerClock(Time, bPaused, .25, 2., 3., bContact ? TOptional<double>(2.75) : TOptional<double>(), bCovered);
	};
	Advance(false);
	TestEqual(TEXT("The rate decides how far time moves"), Time, 1.5);
	for (int32 Frame = 0; Frame < 4; ++Frame)
	{
		Advance(true);
		TestEqual(TEXT("Time stands still behind a menu"), Time, 1.5);
		TestFalse(TEXT("A menu does not count as a pause"), bPaused);
	}
	Advance(false);
	TestEqual(TEXT("Afterwards one frame moves one frame"), Time, 2.);
	bPaused = true;
	Advance(true);
	Advance(false);
	TestEqual(TEXT("A paused recording stays paused"), Time, 2.);
	TestTrue(TEXT("Also after a menu"), bPaused);
	bPaused = false;
	Time = 2.75;
	Advance(true);
	TestEqual(TEXT("Behind a menu it does not reach its end"), Time, 2.75);
	TestFalse(TEXT("And does not pause there"), bPaused);
	Advance(false);
	TestEqual(TEXT("It stops at the end"), Time, 3.);
	TestTrue(TEXT("And is paused"), bPaused);
	bPaused = false;
	Time = 2.5;
	Advance(true, true);
	TestEqual(TEXT("Behind a menu it does not reach a contact"), Time, 2.5);
	Advance(false, true);
	TestEqual(TEXT("The first contact stops it"), Time, 2.75);
	TestTrue(TEXT("Paused at the contact"), bPaused);
	return true;
}
#endif
