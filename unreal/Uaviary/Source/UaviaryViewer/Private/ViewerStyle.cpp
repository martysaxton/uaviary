#include "ViewerStyle.h"

#include "Blueprint/WidgetTree.h"
#include "Components/Border.h"
#include "Components/Button.h"
#include "Components/TextBlock.h"
#include "Styling/CoreStyle.h"

namespace ViewerStyle
{
	FSlateFontInfo Font(ETextSize Size)
	{
		const int32 Points = Size == ETextSize::Title ? 32 : Size == ETextSize::Heading ? 22 : 16;
		return FCoreStyle::GetDefaultFontStyle(Size == ETextSize::Body ? "Regular" : "Bold", Points);
	}

	FLinearColor Panel() { return FLinearColor(0.012f, 0.014f, 0.018f, 0.96f); }
	FLinearColor Button() { return FLinearColor(0.05f, 0.055f, 0.065f, 1.f); }
	FLinearColor Accent() { return FLinearColor(0.25f, 0.55f, 0.95f, 1.f); }
	FLinearColor Text() { return FLinearColor(0.92f, 0.93f, 0.95f, 1.f); }
	FLinearColor QuietText() { return FLinearColor(0.45f, 0.47f, 0.5f, 1.f); }
	FLinearColor Warning() { return FLinearColor(1.f, 0.35f, 0.35f, 1.f); }
	FLinearColor Decided() { return FLinearColor(0.1f, 0.9f, 0.2f, 1.f); }
	FLinearColor Actual() { return FLinearColor(0.3f, 0.6f, 1.f, 1.f); }
	FLinearColor Path() { return FLinearColor(1.f, 0.6f, 0.05f, 1.f); }

	UTextBlock* MakeText(UWidgetTree* Tree, const FString& Text, ETextSize Size)
	{
		UTextBlock* Block = Tree->ConstructWidget<UTextBlock>();
		Block->SetText(FText::FromString(Text));
		Block->SetFont(Font(Size));
		Block->SetColorAndOpacity(FSlateColor(ViewerStyle::Text()));
		return Block;
	}

	UButton* MakeButton(UWidgetTree* Tree, const FString& Label)
	{
		UButton* Made = Tree->ConstructWidget<UButton>();
		FButtonStyle Style = Made->GetStyle();
		Style.Normal.TintColor = FSlateColor(Button());
		Style.Hovered.TintColor = FSlateColor(Accent());
		Style.Pressed.TintColor = FSlateColor(Accent() * 0.8f);
		Style.Disabled.TintColor = FSlateColor(Button() * 0.6f);
		Style.NormalPadding = Style.PressedPadding = FMargin(20.f, 10.f);
		Made->SetStyle(Style);
		Made->SetContent(MakeText(Tree, Label));
		return Made;
	}

	UBorder* MakePanel(UWidgetTree* Tree)
	{
		UBorder* Border = Tree->ConstructWidget<UBorder>();
		Border->SetBrushColor(Panel());
		return Border;
	}
}
