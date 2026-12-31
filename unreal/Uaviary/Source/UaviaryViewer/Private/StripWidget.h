#pragma once

#include "CoreMinimal.h"
#include "Components/Widget.h"
#include "ViewerWidgets.h"
#include "StripWidget.generated.h"

class SStrip;

/** One strip's points in time order. */
struct FStripSeries
{
	TArray<double> Times;
	TArray<double> Values;
};

/** What a strip shows, shared by the UWidget (which is told) and its Slate widget (which paints). */
struct FStripState
{
	FString Name;
	FString Unit;
	FLinearColor Colour = FLinearColor::White;
	FString EmptyNote;                     // shown instead of a line when the series is empty
	FStripSeries Series;
	double Start = 0., End = 1., T = 0.;
	double Low = 0., High = 1.;            // the value range painted, bottom to top
	double Ceiling = 0.;                   // the top of the range at most this (0: none); higher values touch the top
	FViewerSeekDelegate OnSeek;
};

/** A line of values over the flight's time. A click or drag goes to that moment. */
UCLASS()
class UStripWidget : public UWidget
{
	GENERATED_BODY()

public:
	UStripWidget();

	/** A ceiling (0: none) keeps a few far values from flattening the near ones. */
	void Setup(const FString& Name, const FString& Unit, const FLinearColor& Colour, const FString& EmptyNote, double Ceiling);
	/** The series over the flight's time from Start to End; the range is fitted to it (and to zero). */
	void SetSeries(const FStripSeries& Series, double Start, double End);
	void SetTime(double T) { State->T = T; }

	/** Click or drag on the strip: the time under the pointer. */
	FViewerSeekDelegate& OnSeek() { return State->OnSeek; }

	static constexpr float LabelHeight = 22.f;     // above the line, so that neither hides the other
	static constexpr float Height = LabelHeight + 30.f;

protected:
	virtual TSharedRef<SWidget> RebuildWidget() override;
	virtual void ReleaseSlateResources(bool bReleaseChildren) override;

private:
	void FitRange();

	TSharedRef<FStripState> State;
	TSharedPtr<SStrip> Strip;
};
