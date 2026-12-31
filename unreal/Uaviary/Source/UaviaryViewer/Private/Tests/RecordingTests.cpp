#include "SampleFlight.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "Recording.h"

using ViewerTests::FSampleFlight;

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerRecordingTest, "Uaviary.Viewer.Recording.Reads", ViewerTests::Flags)
bool FViewerRecordingTest::RunTest(const FString&)
{
	const uint8 Abc[] = {'a', 'b', 'c'};
	TestEqual(TEXT("SHA-256's own example"), FRecording::Sha256(Abc), FString(TEXT("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")));

	const FString Folder = ViewerTests::Folder(TEXT("read"));
	FSampleFlight().Write(Folder);
	FString Error;
	const TSharedPtr<FRecording> Flight = FRecording::Read(Folder, Error);
	if (!TestTrue(TEXT("Read: ") + Error, Flight.IsValid())) return false;
	TestTrue(TEXT("What was flown"), Flight->Vehicle == TEXT("x650") && Flight->Status == TEXT("pass") && Flight->Reason.IsEmpty());
	TestTrue(TEXT("The drone's size"), Flight->BodyHeight == .2 && Flight->Wheelbase == .65);
	TestEqual(TEXT("Start"), Flight->Start(), ViewerTests::StartS, 1e-9);
	TestEqual(TEXT("End"), Flight->End(), ViewerTests::EndS, 1e-9);
	TestTrue(TEXT("Course"), Flight->Course && Flight->Course->Spheres.Num() == 2);
	for (const double T : {4., 5.51, 7.333, 9.999, 11.4, 13.})
	{
		const FString At = FString::Printf(TEXT(" at %g s"), T);
		TestTrue(TEXT("Position, also between two lines") + At, Flight->Position(T).Equals(FSampleFlight::Position(T), 1e-3));
		TestTrue(TEXT("Attitude") + At, Flight->Attitude(T).Equals(FQuat(0., 0., UE_DOUBLE_INV_SQRT_2, UE_DOUBLE_INV_SQRT_2), 1e-5));
	}
	TestTrue(TEXT("Velocity"), Flight->Velocity(8.02).Equals({2., 0., 0.}, 1e-3));
	TestTrue(TEXT("Before the start"), Flight->Position(0.).Equals(Flight->Positions[0]));
	TestTrue(TEXT("After the end"), Flight->Position(99.).Equals(Flight->Positions.Last()));

	TestEqual(TEXT("Every decision"), Flight->Decisions.Num(), 10);
	TestTrue(TEXT("Its velocity"), Flight->Decisions[0].VelocityNed.Equals({2., .25, -.5}));
	TestTrue(TEXT("Its picture"), Flight->Decisions[0].Width == 2 && Flight->Decisions[0].Depth == TArray<uint16>({1500, 3000}));
	for (int32 I = 0; I < Flight->Decisions.Num(); ++I)
	{
		const double T = Flight->Decisions[I].T;
		TestEqual(TEXT("A decision counts from its very moment"), Flight->Decision(T), I);
		TestEqual(TEXT("Not a nanosecond earlier"), Flight->Decision(T - 1e-9), I - 1);
	}
	TestEqual(TEXT("The last one is forgotten after a second"), Flight->Decision(11.6), static_cast<int32>(INDEX_NONE));
	TestEqual(TEXT("One decision forward"), Flight->StepDecision(6.7, false), 7., 1e-9);
	TestEqual(TEXT("From one to the next"), Flight->StepDecision(7., false), 7.5, 1e-9);
	TestEqual(TEXT("One decision back"), Flight->StepDecision(7., true), 6.5, 1e-9);
	TestEqual(TEXT("No decision before the first"), Flight->StepDecision(6., true), 6.);

	TestEqual(TEXT("Before any command"), Flight->Phase(4.5), FString(TEXT("before the first command")));
	TestEqual(TEXT("During one"), Flight->Phase(5.5), FString(TEXT("takeoffAsync is running")));
	TestEqual(TEXT("After one"), Flight->Phase(9.), FString(TEXT("takeoffAsync is done")));
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerRecordingWithoutTest, "Uaviary.Viewer.Recording.WithoutDecisionsOrCourse", ViewerTests::Flags)
bool FViewerRecordingWithoutTest::RunTest(const FString&)
{
	const FString Folder = ViewerTests::Folder(TEXT("plain"));
	FSampleFlight Sample;
	Sample.bCourse = Sample.bDecisions = false;
	Sample.Write(Folder);
	FString Error;
	const TSharedPtr<FRecording> Flight = FRecording::Read(Folder, Error);
	if (!TestTrue(TEXT("Read: ") + Error, Flight.IsValid())) return false;
	TestTrue(TEXT("No decisions"), Flight->Decisions.IsEmpty() && Flight->Decision(8.) == INDEX_NONE);
	TestEqual(TEXT("Nowhere to step"), Flight->StepDecision(8., false), 8.);
	TestFalse(TEXT("No spheres to be near"), Flight->Course.IsSet() || Flight->Clearance(FVector::ZeroVector).IsSet() || Flight->LowestClearance().IsSet());
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerRecordingJumpsTest, "Uaviary.Viewer.Recording.Jumps", ViewerTests::Flags)
bool FViewerRecordingJumpsTest::RunTest(const FString&)
{
	const FString Folder = ViewerTests::Folder(TEXT("jumps"));
	FSampleFlight Sample;
	auto Read = [&]
	{
		Sample.Write(Folder);
		FString Error;
		const TSharedPtr<FRecording> Flight = FRecording::Read(Folder, Error);
		TestTrue(TEXT("Read: ") + Error, Flight.IsValid());
		return Flight;
	};
	Sample.Contacts = {{4.02, TEXT("Floor")}, {5.03, TEXT("Floor")}, {11.98, TEXT("Floor")}, {12.5, TEXT("Floor")}};
	TSharedPtr<FRecording> Flight = Read();
	if (!Flight) return false;
	// The second sphere's centre is 1.5 m beside the path at 8 m north, and both have a radius of 1 m.
	const TOptional<double> Lowest = Flight->LowestClearance();
	TestTrue(TEXT("Closest to a sphere"), Lowest && FMath::IsNearlyEqual(*Lowest, 10., 1e-6));
	TestEqual(TEXT("How close"), *Flight->Clearance(Flight->Position(10.)), .5, 1e-6);
	TestNull(TEXT("Standing, starting and landing are no contact"), Flight->FirstContact());

	// Between two lines of the track, and listed again while it lasts.
	Sample.Contacts.Insert({{10.013, TEXT("Sphere1")}, {10.06, TEXT("Sphere1")}}, 2);
	Flight = Read();
	const FContact* First = Flight ? Flight->FirstContact() : nullptr;
	TestTrue(TEXT("The first touch of a sphere"), First && First->Object == TEXT("Sphere1") && FMath::IsNearlyEqual(First->T, 10.013, 1e-9));
	Sample.Contacts = {{5.5, TEXT("Sphere0")}};
	Flight = Read();
	TestNotNull(TEXT("A sphere counts at any time"), Flight ? Flight->FirstContact() : nullptr);
	Sample.Contacts = {{9., TEXT("Floor")}};
	Flight = Read();
	TestNotNull(TEXT("The ground counts in the air"), Flight ? Flight->FirstContact() : nullptr);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FViewerRecordingDamageTest, "Uaviary.Viewer.Recording.MissingAndDamagedFiles", ViewerTests::Flags)
bool FViewerRecordingDamageTest::RunTest(const FString&)
{
	const FString Folder = ViewerTests::Folder(TEXT("damage"));
	const FSampleFlight Sample;
	FString Error;
	auto Refused = [&](const FString& What, const FString& Reason)
	{
		Error.Reset();
		TestFalse(What, FRecording::Read(Folder, Error).IsValid());
		TestTrue(FString::Printf(TEXT("%s gives '%s', not '%s'"), *What, *Reason, *Error), Error.StartsWith(Reason));
	};
	for (const TCHAR* Name : ViewerTests::Files)
	{
		Sample.Write(Folder);
		const FString File = Folder / Name;
		TArray<uint8> Bytes;
		FFileHelper::LoadFileToArray(Bytes, *File);
		TArray<uint8> Cut = Bytes, Changed = Bytes;
		Cut.SetNum(Bytes.Num() - 20);
		Changed[1] ^= 1;		// one letter
		for (const TArray<uint8>& Damaged : {Cut, Changed, TArray<uint8>(), TArray<uint8>({0xff, 0, '{'})})
		{
			FFileHelper::SaveArrayToFile(Damaged, *File);
			Refused(FString::Printf(TEXT("%s with %d bytes"), Name, Damaged.Num()), FString(TEXT("damaged: ")) + Name);
		}
		IFileManager::Get().Delete(*File);
		Refused(FString(TEXT("Without ")) + Name, FString(TEXT("missing: ")) + Name);
	}

	Sample.Write(Folder);
	FString Header;
	FFileHelper::LoadFileToString(Header, *(Folder / TEXT("recording.json")));
	auto With = [&](const TCHAR* Good, const TCHAR* Bad)
	{
		TestTrue(TEXT("The sample has it"), Header.Contains(Good));
		FSampleFlight::Save(Folder / TEXT("recording.json"), Header.Replace(Good, Bad));
	};
	With(TEXT("{\"schema\": 1, \"run_id\""), TEXT("{\"schema\": 2, \"run_id\""));
	Refused(TEXT("A newer format"), TEXT("recording.json was made by a newer version"));
	for (const TCHAR* Part : {TEXT("\"run_id\""), TEXT("\"status\""), TEXT("\"course\""), TEXT("\"wheelbase_m\""), TEXT("\"contacts\""), TEXT("\"files\""), TEXT("\"spheres\"")})
	{
		With(Part, TEXT("\"other\""));
		Refused(FString::Printf(TEXT("Without %s"), Part), TEXT("damaged: recording.json"));
	}

	// The digest is right, but the lines are not.
	const FString Track = Sample.Track();
	for (const FString& Bad : {Track.Replace(TEXT("4050000000"), TEXT("4000000000")), Track.Replace(TEXT("0.707107"), TEXT("nan")), Track.Replace(TEXT("qw"), TEXT("w")), Track.Left(60)})
	{
		Sample.WriteWith(Folder, Bad);
		Refused(TEXT("A track that makes no sense"), TEXT("damaged: track.csv"));
	}
	Sample.Write(Folder);
	TestTrue(TEXT("Undamaged again"), FRecording::Read(Folder, Error).IsValid());
	return true;
}
#endif
