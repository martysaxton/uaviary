#pragma once

#include "CoreMinimal.h"
#include "Blueprint/UserWidget.h"
#include "ViewerPicture.generated.h"

class UTexture2D;
class UTextureRenderTarget2D;

/** A picture that fills its box: a camera's view, or depth coloured by distance. */
UCLASS()
class UViewerPicture : public UUserWidget
{
	GENERATED_BODY()

public:
	/** Depth in millimetres, row by row. 0 is no measurement and stays black. */
	void SetDepth(int32 Width, int32 Height, TConstArrayView<uint16> Millimetres);
	void SetCamera(UTextureRenderTarget2D* Target);
	void Clear() { Shown = nullptr; }

	/** From red nearby to blue at FarM and beyond. */
	static FColor Colour(uint16 Millimetres);
	static constexpr double FarM = 10.;

protected:
	virtual TSharedRef<SWidget> RebuildWidget() override;
	virtual int32 NativePaint(const FPaintArgs& Args, const FGeometry& Geometry, const FSlateRect& CullingRect,
		FSlateWindowElementList& Out, int32 LayerId, const FWidgetStyle& WidgetStyle, bool bParentEnabled) const override;

private:
	UPROPERTY(Transient) TObjectPtr<UTexture2D> Depth;
	UPROPERTY(Transient) TObjectPtr<UObject> Shown;
	FSlateBrush Brush;
};
