#include "StripWidget.h"

#include "Algo/BinarySearch.h"
#include "ViewerStyle.h"
#include "Rendering/DrawElements.h"
#include "Styling/CoreStyle.h"
#include "Widgets/SLeafWidget.h"

/** The strip's Slate side: paints the state it shares with its UStripWidget, and seeks on click or drag. */
class SStrip : public SLeafWidget
{
public:
	SLATE_BEGIN_ARGS(SStrip) {}
	SLATE_END_ARGS()

	void Construct(const FArguments&, const TSharedRef<FStripState>& InState)
	{
		State = InState;
	}

	virtual FVector2D ComputeDesiredSize(float) const override
	{
		return FVector2D(200., UStripWidget::Height);
	}

	virtual int32 OnPaint(const FPaintArgs& Args, const FGeometry& Geometry, const FSlateRect& CullingRect,
		FSlateWindowElementList& Out, int32 LayerId, const FWidgetStyle& WidgetStyle, bool bParentEnabled) const override
	{
		const FStripState& S = *State;
		const FVector2f Size(Geometry.GetLocalSize());
		const FSlateBrush* White = FCoreStyle::Get().GetBrush(TEXT("WhiteBrush"));
		const double Span = FMath::Max(S.End - S.Start, 1e-3);
		const double Range = FMath::Max(S.High - S.Low, 1e-6);
		auto X = [&](double At) { return static_cast<float>((At - S.Start) / Span * Size.X); };
		auto Y = [&](double Value) { return static_cast<float>((1. - FMath::Clamp((Value - S.Low) / Range, 0., 1.)) * (Size.Y - UStripWidget::LabelHeight - 4.f) + UStripWidget::LabelHeight + 2.f); };
		auto Box = [&](float Left, float Top, float Width, float Height, const FLinearColor& Colour, int32 Layer)
		{
			FSlateDrawElement::MakeBox(Out, Layer, Geometry.ToPaintGeometry(FVector2f(Width, Height),
				FSlateLayoutTransform(FVector2f(Left, Top))), White, ESlateDrawEffect::None, Colour);
		};

		Box(0.f, 0.f, Size.X, Size.Y, ViewerStyle::Panel(), LayerId);
		if (S.Low < 0. && S.High > 0.)
		{
			Box(0.f, Y(0.), Size.X, 1.f, ViewerStyle::QuietText() * FLinearColor(1.f, 1.f, 1.f, 0.4f), LayerId + 1);
		}
		// The line, broken where a value is missing; a lone value is a dot.
		TArray<FVector2f> Run;
		auto Flush = [&]()
		{
			if (Run.Num() == 1)
			{
				Box(Run[0].X - 1.f, Run[0].Y - 1.f, 2.f, 2.f, S.Colour, LayerId + 2);
			}
			else if (Run.Num() > 1)
			{
				FSlateDrawElement::MakeLines(Out, LayerId + 2, Geometry.ToPaintGeometry(), Run, ESlateDrawEffect::None, S.Colour, true, 1.5f);
			}
			Run.Reset();
		};
		const TArray<double>& Times = S.Series.Times;
		const TArray<double>& Values = S.Series.Values;
		float LastX = -1.f;
		for (int32 I = 0; I < Times.Num() && I < Values.Num(); ++I)
		{
			if (FMath::IsNaN(Values[I]))
			{
				Flush();
				LastX = -1.f;
				continue;
			}
			const float PointX = X(Times[I]);
			if (Run.Num() > 1 && PointX - LastX < 0.5f && I + 1 < Times.Num() && !FMath::IsNaN(Values[I + 1]))
			{
				continue;     // more points than pixels: every half pixel is enough
			}
			Run.Add(FVector2f(PointX, Y(Values[I])));
			LastX = PointX;
		}
		Flush();

		Box(X(S.T) - 1.f, 0.f, 2.f, Size.Y, ViewerStyle::Accent(), LayerId + 3);

		// The label: the name, the value now and the range painted.
		FSlateFontInfo Font = ViewerStyle::Font(ViewerStyle::ETextSize::Body);
		Font.Size = FMath::Max(8.f, Font.Size - 4.f);
		FString Label = S.Name;
		if (Times.IsEmpty())
		{
			Label += TEXT("   ") + S.EmptyNote;
		}
		else
		{
			const int32 At = FMath::Clamp(Algo::UpperBound(Times, S.T) - 1, 0, Values.Num() - 1), Next = FMath::Min(At + 1, Values.Num() - 1);
			const double Share = Next > At ? FMath::Clamp((S.T - Times[At]) / (Times[Next] - Times[At]), 0., 1.) : 0.;
			Label += FString::Printf(TEXT("   %.2f %s      (%.2f to %.2f)"), FMath::Lerp(Values[At], Values[Next], Share), *S.Unit, S.Low, S.High);
		}
		FSlateDrawElement::MakeText(Out, LayerId + 4, Geometry.ToPaintGeometry(FVector2f(Size.X - 8.f, Size.Y),
			FSlateLayoutTransform(FVector2f(6.f, 1.f))), Label, Font, ESlateDrawEffect::None, ViewerStyle::Text());
		return LayerId + 4;
	}

	virtual FReply OnMouseButtonDown(const FGeometry& Geometry, const FPointerEvent& Event) override
	{
		if (Event.GetEffectingButton() != EKeys::LeftMouseButton)
		{
			return FReply::Unhandled();
		}
		bDragging = true;
		State->OnSeek.ExecuteIfBound(TimeAt(Geometry, Event));
		return FReply::Handled().CaptureMouse(SharedThis(this));
	}

	virtual FReply OnMouseMove(const FGeometry& Geometry, const FPointerEvent& Event) override
	{
		if (!bDragging)
		{
			return FReply::Unhandled();
		}
		State->OnSeek.ExecuteIfBound(TimeAt(Geometry, Event));
		return FReply::Handled();
	}

	virtual FReply OnMouseButtonUp(const FGeometry&, const FPointerEvent&) override
	{
		if (!bDragging)
		{
			return FReply::Unhandled();
		}
		bDragging = false;
		return FReply::Handled().ReleaseMouseCapture();
	}

	virtual void OnMouseCaptureLost(const FCaptureLostEvent& Event) override
	{
		bDragging = false;
		SLeafWidget::OnMouseCaptureLost(Event);
	}

private:
	double TimeAt(const FGeometry& Geometry, const FPointerEvent& Event) const
	{
		const double Share = Geometry.AbsoluteToLocal(Event.GetScreenSpacePosition()).X / FMath::Max(Geometry.GetLocalSize().X, 1.f);
		return State->Start + FMath::Clamp(Share, 0., 1.) * (State->End - State->Start);
	}

	TSharedPtr<FStripState> State;
	bool bDragging = false;
};

UStripWidget::UStripWidget()
	: State(MakeShared<FStripState>())
{
	SetVisibility(ESlateVisibility::Visible);
}

void UStripWidget::Setup(const FString& Name, const FString& Unit, const FLinearColor& Colour, const FString& EmptyNote, double Ceiling)
{
	State->Ceiling = Ceiling;
	State->Name = Name;
	State->Unit = Unit;
	State->Colour = Colour;
	State->EmptyNote = EmptyNote;
}

void UStripWidget::SetSeries(const FStripSeries& Series, double Start, double End)
{
	State->Series = Series;
	State->Start = Start;
	State->End = FMath::Max(End, Start + 1e-3);
	FitRange();
}

void UStripWidget::FitRange()
{
	double Low = 0., High = 0.;
	for (const double Value : State->Series.Values)
	{
		if (!FMath::IsNaN(Value))
		{
			Low = FMath::Min(Low, Value);
			High = FMath::Max(High, Value);
		}
	}
	if (State->Ceiling > 0.)
	{
		High = FMath::Min(High, State->Ceiling);
	}
	State->Low = Low;
	State->High = High - Low < 1e-6 ? Low + 1. : High;
}

TSharedRef<SWidget> UStripWidget::RebuildWidget()
{
	Strip = SNew(SStrip, State);
	return Strip.ToSharedRef();
}

void UStripWidget::ReleaseSlateResources(bool bReleaseChildren)
{
	Super::ReleaseSlateResources(bReleaseChildren);
	Strip.Reset();
}
