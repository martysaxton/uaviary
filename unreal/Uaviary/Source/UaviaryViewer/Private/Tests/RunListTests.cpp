#include "SampleFlight.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "Blueprint/WidgetTree.h"
#include "Components/Button.h"
#include "RunListWidget.h"
#include "Tests/AutomationCommon.h"
#include "UaviaryViewer.h"

using ViewerTests::FSampleFlight;

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerSamplesTest, "Uaviary.Viewer.RunList.Samples", ViewerTests::Flags)
bool FViewerSamplesTest::RunTest(const FString&)
{
	const FString Folder = ViewerTests::Folder(TEXT("samples")), List = Folder / TEXT("samples.json");
	IFileManager::Get().DeleteDirectory(*Folder, false, true);
	TArray<UaviaryViewer::FRun> Runs;
	FString Error;
	TestFalse(TEXT("No list"), UaviaryViewer::ListSamples(List, Runs, Error));
	TestEqual(TEXT("It is named"), Error, FString(TEXT("missing: samples.json")));

	Error.Reset();
	FSampleFlight::Save(List, TEXT("{\"schema\": 1, \"runs\": []}"));
	TestTrue(TEXT("An empty list is fine: ") + Error, UaviaryViewer::ListSamples(List, Runs, Error) && Runs.IsEmpty() && Error.IsEmpty());

	FSampleFlight().Write(Folder / TEXT("second"));
	FSampleFlight Failed;
	Failed.Contacts = {{10., TEXT("Sphere1")}};
	Failed.Write(Folder / TEXT("first"));
	FSampleFlight::Save(List, TEXT(R"({"schema": 1, "runs": [{"folder": "second", "title": "Second flight"}, {"folder": "first", "title": "First flight"},
		{"folder": "gone", "title": "Lost flight"}]})"));
	if (!TestTrue(TEXT("Listed: ") + Error, UaviaryViewer::ListSamples(List, Runs, Error)) || !TestEqual(TEXT("Every sample"), Runs.Num(), 3)) return false;
	TestTrue(TEXT("In the list's order, with its titles"), Runs[0].Title == TEXT("Second flight") && Runs[1].Title == TEXT("First flight"));
	TestTrue(TEXT("How they ended"), Runs[0].Status == TEXT("pass") && Runs[1].Status == TEXT("fail"));
	TestTrue(TEXT("Both can be watched"), Runs[0].Problem.IsEmpty() && Runs[1].Problem.IsEmpty());
	TestEqual(TEXT("The lost one says why not"), Runs[2].Problem, FString(TEXT("missing: recording.json")));

	for (const TCHAR* Bad : {TEXT("{"), TEXT("[]"), TEXT("{\"schema\": 2, \"runs\": []}"), TEXT("{\"schema\": 1}"),
		TEXT("{\"schema\": 1, \"runs\": [{\"folder\": \"../samples/first\", \"title\": \"Outside\"}]}"), TEXT("{\"schema\": 1, \"runs\": [{\"folder\": \"first\"}]}")})
	{
		FSampleFlight::Save(List, Bad);
		TestFalse(FString(TEXT("Refused: ")) + Bad, UaviaryViewer::ListSamples(List, Runs, Error));
		TestTrue(TEXT("Named, and nothing listed"), Error == TEXT("damaged: samples.json") && Runs.IsEmpty());
	}
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerFlightsTest, "Uaviary.Viewer.RunList.Flights", ViewerTests::Flags)
bool FViewerFlightsTest::RunTest(const FString&)
{
	const FString Folder = ViewerTests::Folder(TEXT("flights"));
	IFileManager::Get().DeleteDirectory(*Folder, false, true);
	TestTrue(TEXT("No folder yet"), UaviaryViewer::ListFlights(Folder).IsEmpty() && UaviaryViewer::ListFlights(FString()).IsEmpty());
	FSampleFlight Sample;
	for (const auto& [Name, Started] : {TPair<const TCHAR*, const TCHAR*>(TEXT("a"), TEXT("2027-01-02T09:00:00.000+00:00")),
		{TEXT("b"), TEXT("2027-01-03T09:00:00.000+00:00")}, {TEXT("c"), TEXT("2027-01-01T09:00:00.000+00:00")}})
	{
		Sample.Started = Started;
		Sample.Write(Folder / Name);
	}
	IFileManager::Get().Delete(*(Folder / TEXT("a/track.csv")));
	FSampleFlight::Save(Folder / TEXT("unfinished/track.csv"), Sample.Track());
	const TArray<UaviaryViewer::FRun> Runs = UaviaryViewer::ListFlights(Folder);
	if (!TestEqual(TEXT("Only folders with a recording"), Runs.Num(), 3)) return false;
	TestTrue(TEXT("Newest first"), Runs[0].Title == TEXT("b") && Runs[1].Title == TEXT("a") && Runs[2].Title == TEXT("c"));
	TestEqual(TEXT("What is missing"), Runs[1].Problem, FString(TEXT("missing: track.csv")));
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerListScreenTest, "Uaviary.Viewer.RunList.Screen", ViewerTests::Flags)
bool FViewerListScreenTest::RunTest(const FString&)
{
	FTestWorldWrapper World;
	if (!TestTrue(TEXT("World"), World.CreateTestWorld(EWorldType::Game))) return false;
	URunListWidget* Screen = CreateWidget<URunListWidget>(World.GetTestWorld());
	Screen->Add(TEXT("Sample runs"), {}, TEXT("There are no sample runs yet."));
	UaviaryViewer::FRun Good, Bad;
	Good.Folder = TEXT("C:/flights/first");
	Good.Title = TEXT("first");
	Good.StartedUtc = TEXT("2027-01-01T12:00:00.000+00:00");
	Good.Status = TEXT("pass");
	Bad.Title = TEXT("second");
	Bad.Problem = TEXT("missing: track.csv");
	Screen->Add(TEXT("Your flights"), {Good, Bad}, TEXT("You have not recorded a flight yet."));
	const TSharedRef<SWidget> Drawn = Screen->TakeWidget();
	Drawn->SlatePrepass();
	const TArray<FString> Lines = Screen->Lines();
	TestTrue(TEXT("An empty list says so"), Lines.Contains(TEXT("There are no sample runs yet.")));
	TestFalse(TEXT("A list with runs does not"), Lines.Contains(TEXT("You have not recorded a flight yet.")));
	TestTrue(TEXT("A run's name, time and result"), Lines.ContainsByPredicate([](const FString& Line)
		{ return Line.Contains(TEXT("first")) && Line.Contains(TEXT("2027-01-01 12:00 UTC")) && Line.Contains(TEXT("passed")); }));
	TestTrue(TEXT("What is wrong with a run"), Lines.ContainsByPredicate([](const FString& Line)
		{ return Line.Contains(TEXT("second")) && Line.Contains(TEXT("missing: track.csv")); }));

	TArray<FString> Chosen;
	Screen->OnChosen.BindLambda([&](const FString& Folder) { Chosen.Add(Folder); });
	Screen->WidgetTree->ForEachWidget([&](UWidget* Widget)
	{
		if (const URunButton* Run = Cast<URunButton>(Widget))
		{
			UButton* Button = CastChecked<UButton>(Run->WidgetTree->RootWidget);
			if (Button->GetIsEnabled()) Button->OnClicked.Broadcast();
		}
	});
	TestEqual(TEXT("Only the run that can be watched is offered"), Chosen, TArray<FString>({Good.Folder}));
	Screen->SetProblem(TEXT("Cannot watch this run"));
	TestTrue(TEXT("A problem"), Screen->Lines().Contains(TEXT("Cannot watch this run")));
	return true;
}
#endif
