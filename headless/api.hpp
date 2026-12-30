// What AirSim's API can offer without Unreal: the vehicle itself, but no pictures, objects or weather.
#pragma once

#include "api/VehicleSimApiBase.hpp"
#include "api/WorldSimApiBase.hpp"
#include "physics/PhysicsWorld.hpp"

namespace uaviary
{
using namespace msr::airlib;

[[noreturn]] inline void unavailable()
{
    throw std::runtime_error("This call needs the rendered simulator. The headless one has only the vehicle.");
}

class WorldApi : public WorldSimApiBase
{
public:
    WorldApi(PhysicsWorld& world, std::string vehicle, std::string settings)
        : world_(world), vehicle_(std::move(vehicle)), settings_(std::move(settings))
    {
    }

    vector<string> listVehicles() const override { return { vehicle_ }; }
    std::string getSettingsString() const override { return settings_; }
    bool isPaused() const override { return world_.isPaused(); }
    void pause(bool is_paused) override { world_.pause(is_paused); }
    void printLogMessage(const std::string& message, const std::string& param, unsigned char) override
    {
        std::cerr << message << param << std::endl;
    }

    bool loadLevel(const std::string&) override { unavailable(); }
    string spawnObject(const std::string&, const std::string&, const Pose&, const Vector3r&, bool, bool) override { unavailable(); }
    bool destroyObject(const std::string&) override { unavailable(); }
    std::vector<std::string> listAssets() const override { unavailable(); }
    void reset() override { unavailable(); }
    void continueForTime(double) override { unavailable(); }
    void continueForFrames(uint32_t) override { unavailable(); }
    void setTimeOfDay(bool, const std::string&, bool, float, float, bool) override { unavailable(); }
    void enableWeather(bool) override { unavailable(); }
    void setWeatherParameter(WeatherParameter, float) override { unavailable(); }
    bool setSegmentationObjectID(const std::string&, int, bool) override { unavailable(); }
    int getSegmentationObjectID(const std::string&) const override { unavailable(); }
    std::vector<std::string> listAnnotationObjects(const std::string&) const override { unavailable(); }
    std::vector<Pose> listAnnotationPoses(const std::string&, bool, bool) const override { unavailable(); }
    bool setAnnotationObjectID(const std::string&, const std::string&, int, bool) override { unavailable(); }
    int getAnnotationObjectID(const std::string&, const std::string&) const override { unavailable(); }
    bool setAnnotationObjectColor(const std::string&, const std::string&, int, int, int, bool) override { unavailable(); }
    std::string getAnnotationObjectColor(const std::string&, const std::string&) const override { unavailable(); }
    bool setAnnotationObjectValue(const std::string&, const std::string&, float, bool) override { unavailable(); }
    float getAnnotationObjectValue(const std::string&, const std::string&) const override { unavailable(); }
    bool setAnnotationObjectTextureByPath(const std::string&, const std::string&, const std::string&, bool) override { unavailable(); }
    bool enableAnnotationObjectTextureByPath(const std::string&, const std::string&, bool) override { unavailable(); }
    std::string getAnnotationObjectTexturePath(const std::string&, const std::string&) const override { unavailable(); }
    bool addVehicle(const std::string&, const std::string&, const Pose&, const std::string&) override { unavailable(); }
    bool setWorldLightVisibility(const std::string&, bool) override { unavailable(); }
    bool setWorldLightIntensity(const std::string&, float) override { unavailable(); }
    bool setVehicleLightVisibility(const std::string&, const std::string&, bool) override { unavailable(); }
    bool setVehicleLightIntensity(const std::string&, const std::string&, float) override { unavailable(); }
    void simFlushPersistentMarkers() override { unavailable(); }
    void simPlotPoints(const vector<Vector3r>&, const vector<float>&, float, float, bool) override { unavailable(); }
    void simPlotLineStrip(const vector<Vector3r>&, const vector<float>&, float, float, bool) override { unavailable(); }
    void simPlotLineList(const vector<Vector3r>&, const vector<float>&, float, float, bool) override { unavailable(); }
    void simPlotArrows(const vector<Vector3r>&, const vector<Vector3r>&, const vector<float>&, float, float, float, bool) override { unavailable(); }
    void simPlotStrings(const vector<std::string>&, const vector<Vector3r>&, float, const vector<float>&, float) override { unavailable(); }
    void simPlotTransforms(const vector<Pose>&, float, float, float, bool) override { unavailable(); }
    void simPlotTransformsWithNames(const vector<Pose>&, const vector<std::string>&, float, float, float, const vector<float>&, float) override { unavailable(); }
    std::vector<std::string> listSceneObjects(const std::string&) const override { unavailable(); }
    std::vector<std::pair<std::string, std::string>> listSceneObjectsTags(const std::string&) const override { unavailable(); }
    std::vector<std::string> listInstanceSegmentationObjects() const override { unavailable(); }
    std::vector<Vector3r> getInstanceSegmentationColorMap() const override { unavailable(); }
    std::vector<Pose> listInstanceSegmentationPoses(bool, bool) const override { unavailable(); }
    Pose getObjectPose(const std::string&, bool) const override { unavailable(); }
    Vector3r getObjectScale(const std::string&) const override { unavailable(); }
    bool setObjectPose(const std::string&, const Pose&, bool) override { unavailable(); }
    bool runConsoleCommand(const std::string&) override { unavailable(); }
    bool setObjectScale(const std::string&, const Vector3r&) override { unavailable(); }
    std::unique_ptr<std::vector<std::string>> swapTextures(const std::string&, int, int, int) override { unavailable(); }
    bool setObjectMaterial(const std::string&, const std::string&, const int) override { unavailable(); }
    bool setObjectMaterialFromTexture(const std::string&, const std::string&, const int) override { unavailable(); }
    vector<MeshPositionVertexBuffersResponse> getMeshPositionVertexBuffers() const override { unavailable(); }
    bool createVoxelGrid(const Vector3r&, const int&, const int&, const int&, const float&, const std::string&) override { unavailable(); }
    void startRecording() override { unavailable(); }
    void stopRecording() override { unavailable(); }
    bool isRecording() const override { unavailable(); }
    void setWind(const Vector3r&) const override { unavailable(); }
    void setExtForce(const Vector3r&) const override { unavailable(); }
    bool testLineOfSightBetweenPoints(const msr::airlib::GeoPoint&, const msr::airlib::GeoPoint&) const override { unavailable(); }
    vector<msr::airlib::GeoPoint> getWorldExtents() const override { unavailable(); }
    CameraInfo getCameraInfo(const CameraDetails&) const override { unavailable(); }
    void setCameraPose(const msr::airlib::Pose&, const CameraDetails&) override { unavailable(); }
    void setCameraFoV(float, const CameraDetails&) override { unavailable(); }
    void setDistortionParam(const std::string&, float, const CameraDetails&) override { unavailable(); }
    std::vector<float> getDistortionParams(const CameraDetails&) const override { unavailable(); }
    std::vector<ImageCaptureBase::ImageResponse> getImages(const std::vector<ImageCaptureBase::ImageRequest>&, const std::string&) const override { unavailable(); }
    std::vector<uint8_t> getImage(ImageCaptureBase::ImageType, const CameraDetails&, const std::string&) const override { unavailable(); }
    std::vector<std::string> getPresetLensSettings(const CameraDetails&) override { unavailable(); }
    std::string getLensSettings(const CameraDetails&) override { unavailable(); }
    void setPresetLensSettings(std::string, const CameraDetails&) override { unavailable(); }
    std::vector<std::string> getPresetFilmbackSettings(const CameraDetails&) override { unavailable(); }
    void setPresetFilmbackSettings(std::string, const CameraDetails&) override { unavailable(); }
    std::string getFilmbackSettings(const CameraDetails&) override { unavailable(); }
    float setFilmbackSettings(float, float, const CameraDetails&) override { unavailable(); }
    float getFocalLength(const CameraDetails&) override { unavailable(); }
    void setFocalLength(float, const CameraDetails&) override { unavailable(); }
    void enableManualFocus(bool, const CameraDetails&) override { unavailable(); }
    float getFocusDistance(const CameraDetails&) override { unavailable(); }
    void setFocusDistance(float, const CameraDetails&) override { unavailable(); }
    float getFocusAperture(const CameraDetails&) override { unavailable(); }
    void setFocusAperture(float, const CameraDetails&) override { unavailable(); }
    void enableFocusPlane(bool, const CameraDetails&) override { unavailable(); }
    std::string getCurrentFieldOfView(const CameraDetails&) override { unavailable(); }
    void addDetectionFilterMeshName(ImageCaptureBase::ImageType, const std::string&, const CameraDetails&, const std::string&) override { unavailable(); }
    void setDetectionFilterRadius(ImageCaptureBase::ImageType, float, const CameraDetails&, const std::string&) override { unavailable(); }
    void clearDetectionMeshNames(ImageCaptureBase::ImageType, const CameraDetails&, const std::string&) override { unavailable(); }
    std::vector<DetectionInfo> getDetections(ImageCaptureBase::ImageType, const CameraDetails&, const std::string&) override { unavailable(); }

private:
    PhysicsWorld& world_;
    std::string vehicle_, settings_;
};

class VehicleApi : public VehicleSimApiBase
{
public:
    VehicleApi(PhysicsWorld& world, const Kinematics& kinematics, const Environment& environment, std::string name)
        : world_(world), kinematics_(kinematics), environment_(environment), name_(std::move(name))
    {
    }

    // Each caller gets a copy from between two physics steps.
    const Kinematics::State* getGroundTruthKinematics() const override
    {
        static thread_local Kinematics::State state;
        state = read();
        return &state;
    }
    Kinematics::State getPhysicsRawKinematics() override { return read(); }
    Pose getPose() const override { return read().pose; }
    const Environment* getGroundTruthEnvironment() const override { return &environment_; }
    std::string getVehicleName() const override { return name_; }
    CollisionInfo getCollisionInfo() const override { return CollisionInfo(); }
    CollisionInfo getCollisionInfoAndReset() override { return CollisionInfo(); }
    int getRemoteControlID() const override { return -1; }
    RCData getRCData() const override { return RCData(); }
    const ImageCaptureBase* getImageCapture() const override { return nullptr; }
    void initialize() override {}
    void toggleTrace() override {}

    bool testLineOfSightToPoint(const GeoPoint&) const override { unavailable(); }
    void setPose(const Pose&, bool) override { unavailable(); }
    void setKinematics(const Kinematics::State&, bool) override { unavailable(); }
    void setPhysicsRawKinematics(const Kinematics::State&) override { unavailable(); }
    CameraInfo getCameraInfo(const std::string&) const override { unavailable(); }
    void setCameraOrientation(const std::string&, const Quaternionr&) override { unavailable(); }
    std::string getRecordFileLine(bool) const override { unavailable(); }
    void setTraceLine(const std::vector<float>&, float) override { unavailable(); }

protected:
    void resetImplementation() override {}

private:
    Kinematics::State read() const
    {
        world_.lock();
        const Kinematics::State state = kinematics_.getState();
        world_.unlock();
        return state;
    }

    PhysicsWorld& world_;
    const Kinematics& kinematics_;
    const Environment& environment_;
    std::string name_;
};
}
