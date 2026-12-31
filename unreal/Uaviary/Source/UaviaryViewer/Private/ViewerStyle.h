#pragma once

#include "CoreMinimal.h"
#include "Fonts/SlateFontInfo.h"

class UBorder;
class UButton;
class UTextBlock;
class UWidgetTree;

/** The viewer's sizes and colours, all in one place. */
namespace ViewerStyle
{
	enum class ETextSize : uint8 { Body, Heading, Title };

	FSlateFontInfo Font(ETextSize Size);
	FLinearColor Panel();
	FLinearColor Button();
	FLinearColor Accent();
	FLinearColor Text();
	FLinearColor QuietText();
	FLinearColor Warning();
	FLinearColor Decided();		// what the pilot decided
	FLinearColor Actual();		// what the drone did
	FLinearColor Path();

	UTextBlock* MakeText(UWidgetTree* Tree, const FString& Text, ETextSize Size = ETextSize::Body);
	UButton* MakeButton(UWidgetTree* Tree, const FString& Label);
	UBorder* MakePanel(UWidgetTree* Tree);
}
